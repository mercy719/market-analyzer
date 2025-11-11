import uuid
import time
import os
import tempfile
import sqlite3
import pandas as pd
from datetime import datetime
from typing import List, Dict, Optional, Tuple, Set
from dataclasses import dataclass, field
from io import BytesIO
import logging
import threading
import signal
import json

from analyze_market import analyze_excel, safe_stderr_print
from app import save_to_db

@dataclass
class BatchJob:
    batch_id: str
    total_files: int
    processed_files: int
    status: str  # pending, processing, completed, failed
    user_keyword: str
    user_country: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    success_count: int = 0
    error_count: int = 0

@dataclass
class BatchResult:
    filename: str
    status: str  # success, error
    error_message: Optional[str] = None
    analysis_result_id: Optional[int] = None

@dataclass
class CleanupTask:
    task_type: str  # 'temp_file', 'batch_job', 'interrupted_processing'
    task_id: str
    file_path: Optional[str] = None
    batch_id: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    retry_count: int = 0

@dataclass
class ErrorRecoveryState:
    batch_id: str
    interrupted_at_file_index: int
    successful_files: List[str] = field(default_factory=list)
    failed_files: List[str] = field(default_factory=list)
    pending_files: List[str] = field(default_factory=list)
    temp_files_to_cleanup: List[str] = field(default_factory=list)
    recovery_attempts: int = 0

class BatchProcessor:
    def __init__(self, db_path="data/market_analyzer.db"):
        self.db_path = db_path
        self.cleanup_tasks: List[CleanupTask] = []
        self.active_batch_jobs: Dict[str, ErrorRecoveryState] = {}
        self._init_database()
        self._init_cleanup_tables()
        self._setup_signal_handlers()

        # Configure logging for error recovery
        self._setup_error_logging()

        # Start background cleanup thread
        self.cleanup_thread = threading.Thread(target=self._background_cleanup_worker, daemon=True)
        self.cleanup_thread.start()

    def _init_database(self):
        """Initialize database schema for batch processing"""
        # Ensure database directory exists
        db_dir = os.path.dirname(self.db_path)
        if not os.path.exists(db_dir):
            os.makedirs(db_dir)

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Create batch_jobs table
        c.execute('''
        CREATE TABLE IF NOT EXISTS batch_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT UNIQUE,
            total_files INTEGER,
            processed_files INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            user_keyword TEXT,
            user_country TEXT,
            created_at TEXT,
            started_at TEXT,
            completed_at TEXT,
            success_count INTEGER DEFAULT 0,
            error_count INTEGER DEFAULT 0
        )
        ''')

        # Create analysis_results table if it doesn't exist (for testing)
        c.execute('''
        CREATE TABLE IF NOT EXISTS analysis_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT,
            product_name TEXT,
            country TEXT,
            asin_count INTEGER,
            total_sales REAL,
            total_sales_volume REAL,
            product_concentration REAL,
            brand_concentration REAL,
            seller_concentration REAL,
            avg_price REAL,
            avg_rating REAL,
            new_product_count INTEGER,
            raw_data TEXT,
            filename TEXT,
            created_at TEXT,
            batch_id TEXT
        )
        ''')

        # Add batch_id column to analysis_results table if it doesn't exist
        c.execute("PRAGMA table_info(analysis_results)")
        columns = [row[1] for row in c.fetchall()]

        if 'batch_id' not in columns:
            c.execute("ALTER TABLE analysis_results ADD COLUMN batch_id TEXT")

        # Create user_notifications table
        c.execute('''
        CREATE TABLE IF NOT EXISTS user_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT,
            notification_type TEXT,  -- 'info', 'warning', 'error', 'success'
            message TEXT,
            details TEXT,  -- JSON formatted details
            created_at TEXT,
            read_status INTEGER DEFAULT 0
        )
        ''')

        conn.commit()
        conn.close()

    def _init_cleanup_tables(self):
        """Initialize cleanup tracking tables"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Create cleanup_tasks table for tracking cleanup operations
        c.execute('''
        CREATE TABLE IF NOT EXISTS cleanup_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_type TEXT,
            task_id TEXT UNIQUE,
            file_path TEXT,
            batch_id TEXT,
            created_at TEXT,
            retry_count INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            completed_at TEXT
        )
        ''')

        # Create error_recovery_state table for tracking interrupted jobs
        c.execute('''
        CREATE TABLE IF NOT EXISTS error_recovery_state (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT UNIQUE,
            interrupted_at_file_index INTEGER,
            successful_files TEXT,  -- JSON array
            failed_files TEXT,      -- JSON array
            pending_files TEXT,     -- JSON array
            temp_files_to_cleanup TEXT,  -- JSON array
            recovery_attempts INTEGER DEFAULT 0,
            created_at TEXT,
            updated_at TEXT
        )
        ''')

        conn.commit()
        conn.close()

    def _setup_error_logging(self):
        """Setup error logging following existing patterns"""
        # Create a logger for batch processing errors
        self.logger = logging.getLogger('batch_processor')
        self.logger.setLevel(logging.INFO)

        # Create file handler for error logs
        log_dir = "logs"
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)

        log_file = os.path.join(log_dir, "batch_processor_errors.log")
        handler = logging.FileHandler(log_file, encoding='utf-8')
        handler.setLevel(logging.INFO)

        # Create formatter that matches existing pattern
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        handler.setFormatter(formatter)

        # Add handler to logger if not already added
        if not self.logger.handlers:
            self.logger.addHandler(handler)

    def _setup_signal_handlers(self):
        """Setup signal handlers for graceful shutdown"""
        import threading

        # Only setup signal handlers in main thread
        if threading.current_thread() is threading.main_thread():
            try:
                def signal_handler(signum, frame):
                    safe_stderr_print(f"Received signal {signum}, initiating cleanup...")
                    self._emergency_cleanup()
                    # Restore original signal handler and re-raise signal
                    signal.signal(signum, signal.SIG_DFL)
                    raise KeyboardInterrupt("Interrupted by user")

                # Register signal handlers for graceful shutdown
                signal.signal(signal.SIGINT, signal_handler)
                signal.signal(signal.SIGTERM, signal_handler)
            except (ValueError, RuntimeError) as e:
                # Signal setup failed, but continue without signal handlers
                safe_stderr_print(f"Warning: Could not setup signal handlers: {str(e)}")
        else:
            # Not in main thread, skip signal handler setup
            safe_stderr_print("Skipping signal handler setup in non-main thread")

    def _log_error(self, message: str, batch_id: str = None, filename: str = None):
        """Log error using existing patterns and new logging system"""
        # Use existing safe_stderr_print pattern
        safe_stderr_print(f"[BATCH ERROR] {message}")

        # Add context if available
        if batch_id:
            safe_stderr_print(f"[BATCH ID] {batch_id}")
        if filename:
            safe_stderr_print(f"[FILE] {filename}")

        # Also log to file for persistence
        log_message = message
        if batch_id or filename:
            context = []
            if batch_id:
                context.append(f"batch_id={batch_id}")
            if filename:
                context.append(f"file={filename}")
            log_message += f" ({', '.join(context)})"

        self.logger.error(log_message)

    def _log_info(self, message: str, batch_id: str = None):
        """Log info message using existing patterns"""
        # Use existing safe_stderr_print pattern
        safe_stderr_print(f"[BATCH INFO] {message}")

        # Add context if available
        if batch_id:
            safe_stderr_print(f"[BATCH ID] {batch_id}")

        # Also log to file
        log_message = message
        if batch_id:
            log_message += f" (batch_id={batch_id})"

        self.logger.info(log_message)

    def create_batch_job(self, files: List, user_keyword: str, user_country: str) -> str:
        """Create batch job record in database"""
        batch_id = str(uuid.uuid4())
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        INSERT INTO batch_jobs (
            batch_id, total_files, user_keyword, user_country, created_at
        ) VALUES (?, ?, ?, ?, ?)
        ''', (batch_id, len(files), user_keyword, user_country, created_at))

        conn.commit()
        conn.close()

        return batch_id

    def update_batch_progress(self, batch_id: str, processed_files: int, status: str = None):
        """Update batch job progress"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        if status:
            c.execute('''
            UPDATE batch_jobs
            SET processed_files = ?, status = ?
            WHERE batch_id = ?
            ''', (processed_files, status, batch_id))
        else:
            c.execute('''
            UPDATE batch_jobs
            SET processed_files = ?
            WHERE batch_id = ?
            ''', (processed_files, batch_id))

        conn.commit()
        conn.close()

    def complete_batch_job(self, batch_id: str, results: List[BatchResult]):
        """Mark batch job as completed with results summary"""
        success_count = len([r for r in results if r.status == "success"])
        error_count = len([r for r in results if r.status == "error"])
        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        UPDATE batch_jobs
        SET processed_files = total_files, status = 'completed',
            success_count = ?, error_count = ?, completed_at = ?
        WHERE batch_id = ?
        ''', (success_count, error_count, completed_at, batch_id))

        conn.commit()
        conn.close()

    def process_single_file(self, file, user_keyword: str, user_country: str, batch_id: str) -> BatchResult:
        """Process individual file using existing patterns with enhanced error handling"""
        tmp_filepath = None
        try:
            # Validate file before processing
            if file.size == 0:
                return BatchResult(filename=file.name, status="error", error_message="文件为空")

            # Use existing file handling pattern from app.py
            with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp_file:
                # Write file content with timeout
                file_content = file.getvalue()
                if len(file_content) == 0:
                    return BatchResult(filename=file.name, status="error", error_message="文件内容为空")

                tmp_file.write(file_content)
                tmp_filepath = tmp_file.name

            # Use existing analysis function with timeout protection
            import threading
            import concurrent.futures

            def timeout_handler(signum, frame):
                raise TimeoutError("文件分析超时")

            # Use different timeout mechanisms based on thread context
            if threading.current_thread() is threading.main_thread():
                # Main thread - use signal-based timeout
                try:
                    signal.signal(signal.SIGALRM, timeout_handler)
                    signal.alarm(30)

                    try:
                        result_df = analyze_excel(tmp_filepath)
                    finally:
                        signal.alarm(0)  # Cancel the alarm
                except (ValueError, RuntimeError):
                    # Signal setup failed, fall back to thread-based timeout
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                        future = executor.submit(analyze_excel, tmp_filepath)
                        try:
                            result_df = future.result(timeout=30)
                        except concurrent.futures.TimeoutError:
                            future.cancel()
                            raise TimeoutError("文件分析超时")
            else:
                # Non-main thread - use thread-based timeout
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(analyze_excel, tmp_filepath)
                    try:
                        result_df = future.result(timeout=30)
                    except concurrent.futures.TimeoutError:
                        future.cancel()
                        raise TimeoutError("文件分析超时")

            # Validate analysis result
            if result_df is None or result_df.empty:
                return BatchResult(filename=file.name, status="error", error_message="分析结果为空")

            # Check for existing error handling pattern
            if '错误' in result_df.columns:
                error_msg = result_df['错误'].values[0]
                if pd.notna(error_msg) and str(error_msg).strip():
                    return BatchResult(filename=file.name, status="error", error_message=str(error_msg))

            # Extract product name from filename for this specific file
            extracted_keyword = self._extract_product_name_from_filename(file.name)

            # Validate extracted keyword
            if not extracted_keyword or extracted_keyword.strip() == "":
                extracted_keyword = file.name.replace('.xlsx', '').replace('.xls', '')

            # Use existing save function with extracted keyword and retry mechanism
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    if save_to_db(result_df, file.name, extracted_keyword, user_country):
                        # Update analysis_results record with batch_id
                        self._update_analysis_result_batch_id(file.name, batch_id)
                        return BatchResult(filename=file.name, status="success")
                    else:
                        if attempt == max_retries - 1:
                            return BatchResult(filename=file.name, status="error", error_message="数据库保存失败")
                        time.sleep(0.5)  # Wait before retry
                except Exception as db_error:
                    if attempt == max_retries - 1:
                        return BatchResult(filename=file.name, status="error", error_message=f"数据库错误: {str(db_error)}")
                    time.sleep(0.5)

            return BatchResult(filename=file.name, status="success")

        except TimeoutError as te:
            return BatchResult(filename=file.name, status="error", error_message=f"处理超时: {str(te)}")
        except MemoryError:
            return BatchResult(filename=file.name, status="error", error_message="内存不足，文件可能过大")
        except Exception as e:
            # Use existing error pattern with more detailed error info
            error_msg = f"处理失败: {str(e)}"
            safe_stderr_print(f"Batch processing error for {file.name}: {str(e)}")
            return BatchResult(filename=file.name, status="error", error_message=error_msg)

        finally:
            # Use existing cleanup pattern from app.py
            try:
                if tmp_filepath and os.path.exists(tmp_filepath):
                    os.unlink(tmp_filepath)
            except Exception as cleanup_error:
                safe_stderr_print(f"Failed to cleanup temp file {tmp_filepath}: {cleanup_error}")

    def _extract_product_name_from_filename(self, filename: str) -> str:
        """Extract product name from filename, fallback to filename itself if parsing fails"""
        try:
            from filename_parser import FilenameParser
            parser = FilenameParser()
            product_name, _ = parser.parse_filename(filename)

            if product_name and product_name != "未知产品":
                return product_name
            else:
                # Fallback: use filename without extension
                return filename.replace('.xlsx', '').replace('.xls', '')
        except Exception as e:
            safe_stderr_print(f"Failed to extract product name from {filename}: {str(e)}")
            # Fallback: use filename without extension
            return filename.replace('.xlsx', '').replace('.xls', '')

    def _update_analysis_result_batch_id(self, filename: str, batch_id: str):
        """Update the most recent analysis result for a filename with batch_id"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        UPDATE analysis_results
        SET batch_id = ?
        WHERE filename = ?
        ORDER BY id DESC
        LIMIT 1
        ''', (batch_id, filename))

        conn.commit()
        conn.close()

    def process_batch(self, files: List, user_keyword: str, user_country: str) -> Tuple[str, List[BatchResult]]:
        """Process multiple files using existing analysis engine"""
        batch_id = self.create_batch_job(files, user_keyword, user_country)

        # Update batch job status to processing
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE batch_jobs
        SET status = 'processing', started_at = ?
        WHERE batch_id = ?
        ''', (started_at, batch_id))
        conn.commit()
        conn.close()

        results = []

        for i, file in enumerate(files):
            result = self.process_single_file(file, user_keyword, user_country, batch_id)
            results.append(result)

            # Update progress
            self.update_batch_progress(batch_id, i + 1)

        # Complete batch job
        self.complete_batch_job(batch_id, results)

        return batch_id, results

    def process_batch_with_recovery(self, files: List, user_keyword: str, user_country: str,
                                   resume_batch_id: str = None) -> Tuple[str, List[BatchResult]]:
        """Process multiple files with error recovery and resume capability"""
        if resume_batch_id:
            return self._resume_interrupted_batch(resume_batch_id, files, user_keyword, user_country)
        else:
            return self._process_batch_with_recovery_tracking(files, user_keyword, user_country)

    def _process_batch_with_recovery_tracking(self, files: List, user_keyword: str, user_country: str) -> Tuple[str, List[BatchResult]]:
        """Process batch with comprehensive error tracking"""
        batch_id = self.create_batch_job(files, user_keyword, user_country)

        # Initialize recovery state tracking
        recovery_state = ErrorRecoveryState(
            batch_id=batch_id,
            interrupted_at_file_index=0,
            successful_files=[],
            failed_files=[],
            pending_files=[f.name for f in files],
            temp_files_to_cleanup=[]
        )
        self.active_batch_jobs[batch_id] = recovery_state

        try:
            # Save initial recovery state
            self._save_recovery_state(recovery_state)

            # Update batch job status to processing
            conn = sqlite3.connect(self.db_path)
            c = conn.cursor()
            started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            c.execute('''
            UPDATE batch_jobs
            SET status = 'processing', started_at = ?
            WHERE batch_id = ?
            ''', (started_at, batch_id))
            conn.commit()
            conn.close()

            self._log_info(f"Starting batch processing with {len(files)} files", batch_id)
            self.add_user_notification(batch_id, 'info', f'开始批量处理 {len(files)} 个文件', {
                'total_files': len(files),
                'user_keyword': user_keyword,
                'user_country': user_country
            })

            results = []
            for i, file in enumerate(files):
                try:
                    # Update recovery state before processing this file
                    recovery_state.interrupted_at_file_index = i
                    self._save_recovery_state(recovery_state)

                    # Create temporary file tracking
                    temp_file_path = None
                    cleanup_task_id = str(uuid.uuid4())

                    try:
                        # Process the file
                        result = self.process_single_file_with_cleanup_tracking(
                            file, user_keyword, user_country, batch_id, cleanup_task_id
                        )
                        results.append(result)

                        # Update recovery state based on result
                        if result.status == "success":
                            recovery_state.successful_files.append(file.name)
                            self._log_info(f"Successfully processed file {i+1}/{len(files)}: {file.name}", batch_id)
                        else:
                            recovery_state.failed_files.append(file.name)
                            self._log_error(f"Failed to process file {i+1}/{len(files)}: {file.name} - {result.error_message}",
                                          batch_id, file.name)

                        # Remove from pending
                        if file.name in recovery_state.pending_files:
                            recovery_state.pending_files.remove(file.name)

                        # Update progress
                        self.update_batch_progress(batch_id, i + 1)
                        self._save_recovery_state(recovery_state)

                    except Exception as file_error:
                        # Handle file-level errors
                        error_result = BatchResult(
                            filename=file.name,
                            status="error",
                            error_message=str(file_error)
                        )
                        results.append(error_result)
                        recovery_state.failed_files.append(file.name)

                        if file.name in recovery_state.pending_files:
                            recovery_state.pending_files.remove(file.name)

                        self._log_error(f"Exception processing file {i+1}/{len(files)}: {file.name} - {str(file_error)}",
                                      batch_id, file.name)

                        # Continue processing other files
                        self.update_batch_progress(batch_id, i + 1)
                        self._save_recovery_state(recovery_state)

                except Exception as batch_error:
                    # Handle critical batch-level errors
                    self._log_error(f"Critical error in batch processing: {str(batch_error)}", batch_id)
                    # Mark batch as failed but don't re-raise to allow recovery
                    break

            # Complete batch job
            self.complete_batch_job(batch_id, results)

            # Clean up recovery state
            self._cleanup_recovery_state(batch_id)
            if batch_id in self.active_batch_jobs:
                del self.active_batch_jobs[batch_id]

            success_count = len([r for r in results if r.status == 'success'])
            error_count = len([r for r in results if r.status == 'error'])

            self._log_info(f"Batch processing completed. Success: {success_count}, Failed: {error_count}", batch_id)

            # Add completion notification
            if error_count == 0:
                self.add_user_notification(batch_id, 'success', f'批量处理成功完成！已处理 {success_count} 个文件', {
                    'success_count': success_count,
                    'error_count': error_count,
                    'total_files': len(files)
                })
            else:
                self.add_user_notification(batch_id, 'warning', f'批量处理完成，但有 {error_count} 个文件处理失败', {
                    'success_count': success_count,
                    'error_count': error_count,
                    'total_files': len(files),
                    'failed_files': [r.filename for r in results if r.status == 'error']
                })

            return batch_id, results

        except Exception as e:
            # Handle unexpected errors during batch processing
            self._log_error(f"Unexpected error during batch processing: {str(e)}", batch_id)

            # Mark batch as failed
            self._mark_batch_failed(batch_id, str(e))

            # Save recovery state for potential resume
            self._save_recovery_state(recovery_state)

            # Add error notification
            self.add_user_notification(batch_id, 'error', f'批量处理遇到严重错误: {str(e)}', {
                'error_message': str(e),
                'processed_files': len(recovery_state.successful_files),
                'failed_files': len(recovery_state.failed_files),
                'can_resume': True
            })

            return batch_id, []

    def process_single_file_with_cleanup_tracking(self, file, user_keyword: str, user_country: str,
                                                batch_id: str, cleanup_task_id: str) -> BatchResult:
        """Process individual file with enhanced cleanup tracking"""
        tmp_filepath = None

        try:
            # Use existing file handling pattern from app.py
            with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp_file:
                tmp_file.write(file.getvalue())
                tmp_filepath = tmp_file.name

            # Register cleanup task for this temporary file
            self._register_cleanup_task(cleanup_task_id, 'temp_file', tmp_filepath, batch_id)

            # Track temp file in recovery state
            if batch_id in self.active_batch_jobs:
                self.active_batch_jobs[batch_id].temp_files_to_cleanup.append(tmp_filepath)

            # Use existing analysis function
            result_df = analyze_excel(tmp_filepath)

            # Check for existing error handling pattern
            if '错误' in result_df.columns:
                error_msg = result_df['错误'].values[0]
                return BatchResult(filename=file.name, status="error", error_message=error_msg)

            # Extract product name from filename for this specific file
            extracted_keyword = self._extract_product_name_from_filename(file.name)

            # Use existing save function with extracted keyword
            if save_to_db(result_df, file.name, extracted_keyword, user_country):
                # Update analysis_results record with batch_id
                self._update_analysis_result_batch_id(file.name, batch_id)
                return BatchResult(filename=file.name, status="success")
            else:
                return BatchResult(filename=file.name, status="error", error_message="Database save failed")

        except Exception as e:
            # Use existing error pattern
            self._log_error(f"Batch processing error for {file.name}: {str(e)}", batch_id, file.name)
            return BatchResult(filename=file.name, status="error", error_message=str(e))

        finally:
            # Enhanced cleanup with error handling
            if tmp_filepath:
                cleanup_success = self._safe_cleanup_temp_file(tmp_filepath, cleanup_task_id)
                if not cleanup_success:
                    self._log_error(f"Failed to cleanup temporary file: {tmp_filepath}", batch_id, file.name)

    def _register_cleanup_task(self, task_id: str, task_type: str, file_path: str = None, batch_id: str = None):
        """Register a cleanup task in the database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        INSERT OR REPLACE INTO cleanup_tasks (task_id, task_type, file_path, batch_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        ''', (task_id, task_type, file_path, batch_id, created_at))

        conn.commit()
        conn.close()

    def _safe_cleanup_temp_file(self, file_path: str, task_id: str = None, max_retries: int = 3) -> bool:
        """Safely cleanup temporary file with retry logic"""
        for attempt in range(max_retries):
            try:
                if os.path.exists(file_path):
                    os.unlink(file_path)

                # Mark cleanup task as completed
                if task_id:
                    self._mark_cleanup_task_completed(task_id)

                return True

            except (OSError, IOError) as e:
                self._log_error(f"Cleanup attempt {attempt + 1} failed for {file_path}: {str(e)}")
                if attempt < max_retries - 1:
                    time.sleep(0.1 * (attempt + 1))  # Brief delay before retry
                else:
                    # Mark cleanup task as failed after max retries
                    if task_id:
                        self._mark_cleanup_task_failed(task_id, str(e))
                    return False

        return False

    def _mark_cleanup_task_completed(self, task_id: str):
        """Mark cleanup task as completed"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE cleanup_tasks
        SET status = 'completed', completed_at = ?
        WHERE task_id = ?
        ''', (completed_at, task_id))

        conn.commit()
        conn.close()

    def _mark_cleanup_task_failed(self, task_id: str, error_message: str):
        """Mark cleanup task as failed"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        UPDATE cleanup_tasks
        SET status = 'failed', retry_count = retry_count + 1
        WHERE task_id = ?
        ''', (task_id,))

        conn.commit()
        conn.close()

    def _save_recovery_state(self, recovery_state: ErrorRecoveryState):
        """Save error recovery state to database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updated_at = created_at

        c.execute('''
        INSERT OR REPLACE INTO error_recovery_state (
            batch_id, interrupted_at_file_index, successful_files, failed_files,
            pending_files, temp_files_to_cleanup, recovery_attempts, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            recovery_state.batch_id,
            recovery_state.interrupted_at_file_index,
            json.dumps(recovery_state.successful_files, ensure_ascii=False),
            json.dumps(recovery_state.failed_files, ensure_ascii=False),
            json.dumps(recovery_state.pending_files, ensure_ascii=False),
            json.dumps(recovery_state.temp_files_to_cleanup, ensure_ascii=False),
            recovery_state.recovery_attempts,
            created_at,
            updated_at
        ))

        conn.commit()
        conn.close()

    def _load_recovery_state(self, batch_id: str) -> Optional[ErrorRecoveryState]:
        """Load recovery state from database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT interrupted_at_file_index, successful_files, failed_files,
               pending_files, temp_files_to_cleanup, recovery_attempts
        FROM error_recovery_state
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        conn.close()

        if not row:
            return None

        return ErrorRecoveryState(
            batch_id=batch_id,
            interrupted_at_file_index=row[0],
            successful_files=json.loads(row[1]) if row[1] else [],
            failed_files=json.loads(row[2]) if row[2] else [],
            pending_files=json.loads(row[3]) if row[3] else [],
            temp_files_to_cleanup=json.loads(row[4]) if row[4] else [],
            recovery_attempts=row[5] or 0
        )

    def _cleanup_recovery_state(self, batch_id: str):
        """Clean up recovery state for completed batch"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('DELETE FROM error_recovery_state WHERE batch_id = ?', (batch_id,))
        conn.commit()
        conn.close()

    def _mark_batch_failed(self, batch_id: str, error_message: str):
        """Mark batch job as failed"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE batch_jobs
        SET status = 'failed', completed_at = ?, error_count = error_count + 1
        WHERE batch_id = ?
        ''', (completed_at, batch_id))

        conn.commit()
        conn.close()

        self._log_error(f"Batch job marked as failed: {error_message}", batch_id)

    def get_batch_history(self) -> List[BatchJob]:
        """Retrieve batch job history from database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT batch_id, total_files, processed_files, status, user_keyword, user_country,
               created_at, started_at, completed_at, success_count, error_count
        FROM batch_jobs
        ORDER BY created_at DESC
        ''')

        rows = c.fetchall()
        conn.close()

        batch_jobs = []
        for row in rows:
            batch_job = BatchJob(
                batch_id=row[0],
                total_files=row[1],
                processed_files=row[2],
                status=row[3],
                user_keyword=row[4],
                user_country=row[5],
                created_at=datetime.strptime(row[6], "%Y-%m-%d %H:%M:%S"),
                started_at=datetime.strptime(row[7], "%Y-%m-%d %H:%M:%S") if row[7] else None,
                completed_at=datetime.strptime(row[8], "%Y-%m-%d %H:%M:%S") if row[8] else None,
                success_count=row[9],
                error_count=row[10]
            )
            batch_jobs.append(batch_job)

        return batch_jobs

    def get_batch_job_by_id(self, batch_id: str) -> Optional[BatchJob]:
        """Get a specific batch job by ID"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT batch_id, total_files, processed_files, status, user_keyword, user_country,
               created_at, started_at, completed_at, success_count, error_count
        FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        conn.close()

        if not row:
            return None

        return BatchJob(
            batch_id=row[0],
            total_files=row[1],
            processed_files=row[2],
            status=row[3],
            user_keyword=row[4],
            user_country=row[5],
            created_at=datetime.strptime(row[6], "%Y-%m-%d %H:%M:%S"),
            started_at=datetime.strptime(row[7], "%Y-%m-%d %H:%M:%S") if row[7] else None,
            completed_at=datetime.strptime(row[8], "%Y-%m-%d %H:%M:%S") if row[8] else None,
            success_count=row[9],
            error_count=row[10]
        )

    def get_active_batch_jobs(self) -> List[BatchJob]:
        """Get all active (pending or processing) batch jobs"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT batch_id, total_files, processed_files, status, user_keyword, user_country,
               created_at, started_at, completed_at, success_count, error_count
        FROM batch_jobs
        WHERE status IN ('pending', 'processing')
        ORDER BY created_at DESC
        ''')

        rows = c.fetchall()
        conn.close()

        batch_jobs = []
        for row in rows:
            batch_job = BatchJob(
                batch_id=row[0],
                total_files=row[1],
                processed_files=row[2],
                status=row[3],
                user_keyword=row[4],
                user_country=row[5],
                created_at=datetime.strptime(row[6], "%Y-%m-%d %H:%M:%S"),
                started_at=datetime.strptime(row[7], "%Y-%m-%d %H:%M:%S") if row[7] else None,
                completed_at=datetime.strptime(row[8], "%Y-%m-%d %H:%M:%S") if row[8] else None,
                success_count=row[9],
                error_count=row[10]
            )
            batch_jobs.append(batch_job)

        return batch_jobs

    def cancel_batch_job(self, batch_id: str) -> bool:
        """Cancel a batch job (only if it's pending or processing)"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Check if batch job exists and is cancellable
        c.execute('''
        SELECT status FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        if not row:
            conn.close()
            return False

        current_status = row[0]
        if current_status not in ['pending', 'processing']:
            conn.close()
            return False

        # Update status to cancelled
        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE batch_jobs
        SET status = 'cancelled', completed_at = ?
        WHERE batch_id = ?
        ''', (completed_at, batch_id))

        conn.commit()
        conn.close()
        return True

    def get_batch_job_status(self, batch_id: str) -> Optional[str]:
        """Get the current status of a batch job"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT status FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        conn.close()

        return row[0] if row else None

    def get_batch_job_progress(self, batch_id: str) -> Dict:
        """Get detailed progress information for a batch job"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT total_files, processed_files, status, success_count, error_count,
               created_at, started_at, completed_at
        FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        conn.close()

        if not row:
            return {}

        total_files, processed_files, status, success_count, error_count, created_at, started_at, completed_at = row

        # Calculate progress percentage
        progress_percentage = 0
        if total_files > 0:
            progress_percentage = (processed_files / total_files) * 100

        # Calculate estimated time remaining
        estimated_time_remaining = None
        if status == 'processing' and started_at and processed_files > 0:
            started_dt = datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S")
            elapsed_time = (datetime.now() - started_dt).total_seconds()
            avg_time_per_file = elapsed_time / processed_files
            remaining_files = total_files - processed_files
            estimated_time_remaining = avg_time_per_file * remaining_files

        return {
            'batch_id': batch_id,
            'total_files': total_files,
            'processed_files': processed_files,
            'status': status,
            'success_count': success_count,
            'error_count': error_count,
            'progress_percentage': progress_percentage,
            'estimated_time_remaining': estimated_time_remaining,
            'created_at': created_at,
            'started_at': started_at,
            'completed_at': completed_at
        }

    def get_failed_files_in_batch(self, batch_id: str) -> List[Dict]:
        """Get information about files that failed processing in a batch"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT filename, product_name, country, created_at
        FROM analysis_results
        WHERE batch_id = ? AND (product_name LIKE '%错误%' OR product_name LIKE '%失败%')
        ORDER BY created_at
        ''', (batch_id,))

        rows = c.fetchall()
        conn.close()

        failed_files = []
        for row in rows:
            failed_files.append({
                'filename': row[0],
                'error_message': row[1] if row[1] else '未知错误',
                'country': row[2],
                'failed_at': row[3]
            })

        return failed_files

    def retry_failed_files(self, batch_id: str, files: List, user_keyword: str, user_country: str) -> Tuple[str, List[BatchResult]]:
        """Retry only the files that failed in a previous batch"""
        # Get failed files from the original batch
        failed_files_info = self.get_failed_files_in_batch(batch_id)
        failed_filenames = {info['filename'] for info in failed_files_info}

        # Filter files to retry only the failed ones
        files_to_retry = [file for file in files if file.name in failed_filenames]

        if not files_to_retry:
            return batch_id, []  # No files to retry

        # Create a new batch job for retry
        retry_batch_id = self.create_batch_job(files_to_retry, user_keyword, user_country)

        # Update batch job status to processing
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE batch_jobs
        SET status = 'processing', started_at = ?
        WHERE batch_id = ?
        ''', (started_at, retry_batch_id))
        conn.commit()
        conn.close()

        results = []
        for i, file in enumerate(files_to_retry):
            result = self.process_single_file(file, user_keyword, user_country, retry_batch_id)
            results.append(result)
            self.update_batch_progress(retry_batch_id, i + 1)

        self.complete_batch_job(retry_batch_id, results)
        return retry_batch_id, results

    def _resume_interrupted_batch(self, original_batch_id: str, files: List, user_keyword: str, user_country: str) -> Tuple[str, List[BatchResult]]:
        """Resume an interrupted batch job from the last successful file"""
        # Load the recovery state
        recovery_state = self._load_recovery_state(original_batch_id)
        if not recovery_state:
            self._log_error(f"No recovery state found for batch_id: {original_batch_id}")
            # Fall back to normal processing
            return self._process_batch_with_recovery_tracking(files, user_keyword, user_country)

        # Increment recovery attempts
        recovery_state.recovery_attempts += 1
        if recovery_state.recovery_attempts > 5:
            self._log_error(f"Too many recovery attempts for batch {original_batch_id}, giving up")
            self._mark_batch_failed(original_batch_id, "Too many recovery attempts")
            return original_batch_id, []

        # Create new batch job for the resumed processing
        resumed_batch_id = self.create_batch_job(files, user_keyword, user_country)

        # Update batch job status to processing
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute('''
        UPDATE batch_jobs
        SET status = 'processing', started_at = ?
        WHERE batch_id = ?
        ''', (started_at, resumed_batch_id))
        conn.commit()
        conn.close()

        self._log_info(f"Resuming batch processing from file index {recovery_state.interrupted_at_file_index}", resumed_batch_id)

        # Add resume notification
        self.add_user_notification(resumed_batch_id, 'info', f'恢复批量处理，将从第 {recovery_state.interrupted_at_file_index + 1} 个文件继续', {
            'original_batch_id': original_batch_id,
            'resumed_batch_id': resumed_batch_id,
            'successful_files': len(recovery_state.successful_files),
            'failed_files': len(recovery_state.failed_files),
            'pending_files': len(recovery_state.pending_files),
            'recovery_attempt': recovery_state.recovery_attempts
        })

        # Clean up any orphaned temporary files from previous attempt
        self._cleanup_orphaned_temp_files(recovery_state.temp_files_to_cleanup, resumed_batch_id)

        results = []

        # Process only the failed and pending files
        files_to_process = recovery_state.failed_files + recovery_state.pending_files

        # Map filenames to file objects
        file_map = {f.name: f for f in files}

        processed_count = len(recovery_state.successful_files)

        try:
            for filename in files_to_process:
                if filename not in file_map:
                    self._log_error(f"File {filename} not found in uploaded files, skipping", resumed_batch_id)
                    continue

                file = file_map[filename]

                try:
                    # Create temporary file tracking
                    cleanup_task_id = str(uuid.uuid4())

                    # Process the file
                    result = self.process_single_file_with_cleanup_tracking(
                        file, user_keyword, user_country, resumed_batch_id, cleanup_task_id
                    )
                    results.append(result)

                    processed_count += 1

                    # Update recovery state
                    if result.status == "success":
                        recovery_state.successful_files.append(filename)
                        if filename in recovery_state.failed_files:
                            recovery_state.failed_files.remove(filename)
                        self._log_info(f"Successfully processed file {filename} during resume", resumed_batch_id)
                    else:
                        self._log_error(f"Failed to process file {filename} during resume: {result.error_message}",
                                      resumed_batch_id, filename)

                    # Remove from pending
                    if filename in recovery_state.pending_files:
                        recovery_state.pending_files.remove(filename)

                    # Update progress
                    self.update_batch_progress(resumed_batch_id, processed_count)
                    self._save_recovery_state(recovery_state)

                except Exception as file_error:
                    error_result = BatchResult(
                        filename=filename,
                        status="error",
                        error_message=str(file_error)
                    )
                    results.append(error_result)
                    self._log_error(f"Exception processing file {filename} during resume: {str(file_error)}",
                                  resumed_batch_id, filename)

                    processed_count += 1
                    self.update_batch_progress(resumed_batch_id, processed_count)

            # Complete resumed batch job
            self.complete_batch_job(resumed_batch_id, results)

            # Clean up recovery state
            self._cleanup_recovery_state(original_batch_id)
            if original_batch_id in self.active_batch_jobs:
                del self.active_batch_jobs[original_batch_id]

            self._log_info(f"Resumed batch processing completed. Success: {len([r for r in results if r.status == 'success'])}, "
                          f"Failed: {len([r for r in results if r.status == 'error'])}", resumed_batch_id)

            return resumed_batch_id, results

        except Exception as e:
            self._log_error(f"Error during batch resume: {str(e)}", resumed_batch_id)
            self._mark_batch_failed(resumed_batch_id, str(e))
            self._save_recovery_state(recovery_state)
            return resumed_batch_id, []

    def _cleanup_orphaned_temp_files(self, temp_files: List[str], batch_id: str):
        """Clean up orphaned temporary files from interrupted processing"""
        for temp_file in temp_files:
            try:
                if os.path.exists(temp_file):
                    os.unlink(temp_file)
                    self._log_info(f"Cleaned up orphaned temp file: {temp_file}", batch_id)
            except Exception as e:
                self._log_error(f"Failed to clean up orphaned temp file {temp_file}: {str(e)}", batch_id)

    def _background_cleanup_worker(self):
        """Background thread to handle cleanup tasks"""
        while True:
            try:
                self._process_pending_cleanup_tasks()
                time.sleep(30)  # Run cleanup every 30 seconds
            except Exception as e:
                self._log_error(f"Background cleanup worker error: {str(e)}")
                time.sleep(60)  # Wait longer on error

    def _process_pending_cleanup_tasks(self):
        """Process pending cleanup tasks"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Get pending cleanup tasks older than 5 minutes
        c.execute('''
        SELECT task_id, task_type, file_path, batch_id, retry_count
        FROM cleanup_tasks
        WHERE status = 'pending' AND created_at < datetime('now', '-5 minutes')
        ORDER BY created_at
        LIMIT 50
        ''')

        tasks = c.fetchall()
        conn.close()

        for task in tasks:
            task_id, task_type, file_path, batch_id, retry_count = task

            # Skip if retry count is too high
            if retry_count > 5:
                self._mark_cleanup_task_failed(task_id, "Too many retries")
                continue

            try:
                if task_type == 'temp_file' and file_path and os.path.exists(file_path):
                    if self._safe_cleanup_temp_file(file_path, task_id):
                        self._log_info(f"Background cleanup completed for: {file_path}", batch_id)
                elif task_type == 'batch_job':
                    # Handle batch job cleanup if needed
                    self._mark_cleanup_task_completed(task_id)

            except Exception as e:
                self._log_error(f"Background cleanup failed for task {task_id}: {str(e)}", batch_id)
                self._mark_cleanup_task_failed(task_id, str(e))

    def _emergency_cleanup(self):
        """Emergency cleanup for signal handlers"""
        self._log_info("Starting emergency cleanup...")

        # Clean up all active batch jobs
        for batch_id, recovery_state in self.active_batch_jobs.items():
            self._log_info(f"Emergency cleanup for batch: {batch_id}", batch_id)

            # Clean up temporary files
            self._cleanup_orphaned_temp_files(recovery_state.temp_files_to_cleanup, batch_id)

            # Mark batch as cancelled
            self.cancel_batch_job(batch_id)

        # Process any pending cleanup tasks
        try:
            self._process_pending_cleanup_tasks()
        except Exception as e:
            self._log_error(f"Error during emergency cleanup: {str(e)}")

        self._log_info("Emergency cleanup completed")

    def get_interrupted_batches(self) -> List[Dict]:
        """Get list of batches that can be resumed"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT bj.batch_id, bj.total_files, bj.processed_files, bj.status, bj.user_keyword, bj.user_country,
               bj.created_at, bj.started_at, ers.interrupted_at_file_index, ers.recovery_attempts,
               ers.successful_files, ers.failed_files, ers.pending_files
        FROM batch_jobs bj
        LEFT JOIN error_recovery_state ers ON bj.batch_id = ers.batch_id
        WHERE bj.status IN ('failed', 'processing') AND ers.batch_id IS NOT NULL
        ORDER BY bj.created_at DESC
        ''')

        rows = c.fetchall()
        conn.close()

        interrupted_batches = []
        for row in rows:
            (batch_id, total_files, processed_files, status, user_keyword, user_country,
             created_at, started_at, interrupted_at_file_index, recovery_attempts,
             successful_files_json, failed_files_json, pending_files_json) = row

            interrupted_batches.append({
                'batch_id': batch_id,
                'total_files': total_files,
                'processed_files': processed_files,
                'status': status,
                'user_keyword': user_keyword,
                'user_country': user_country,
                'created_at': created_at,
                'started_at': started_at,
                'interrupted_at_file_index': interrupted_at_file_index,
                'recovery_attempts': recovery_attempts,
                'successful_files': json.loads(successful_files_json) if successful_files_json else [],
                'failed_files': json.loads(failed_files_json) if failed_files_json else [],
                'pending_files': json.loads(pending_files_json) if pending_files_json else [],
                'can_resume': recovery_attempts < 5
            })

        return interrupted_batches

    def get_cleanup_status(self) -> Dict:
        """Get status of cleanup operations"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Get cleanup task statistics
        c.execute('''
        SELECT status, COUNT(*)
        FROM cleanup_tasks
        GROUP BY status
        ''')
        cleanup_stats = dict(c.fetchall())

        # Get recent failed cleanup tasks
        c.execute('''
        SELECT task_type, file_path, created_at, retry_count
        FROM cleanup_tasks
        WHERE status = 'failed' AND created_at > datetime('now', '-1 hour')
        ORDER BY created_at DESC
        LIMIT 10
        ''')
        recent_failed = [
            {'task_type': row[0], 'file_path': row[1], 'created_at': row[2], 'retry_count': row[3]}
            for row in c.fetchall()
        ]

        conn.close()

        return {
            'cleanup_tasks': cleanup_stats,
            'recent_failed_tasks': recent_failed,
            'active_batch_jobs': len(self.active_batch_jobs)
        }

    def get_user_notifications(self, batch_id: str = None, limit: int = 50) -> List[Dict]:
        """Get user notifications for batch job status updates"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        if batch_id:
            c.execute('''
            SELECT id, batch_id, notification_type, message, details, created_at, read_status
            FROM user_notifications
            WHERE batch_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            ''', (batch_id, limit))
        else:
            c.execute('''
            SELECT id, batch_id, notification_type, message, details, created_at, read_status
            FROM user_notifications
            ORDER BY created_at DESC
            LIMIT ?
            ''', (limit,))

        rows = c.fetchall()
        conn.close()

        notifications = []
        for row in rows:
            notification_id, batch_id, notification_type, message, details, created_at, read_status = row
            notifications.append({
                'id': notification_id,
                'batch_id': batch_id,
                'type': notification_type,
                'message': message,
                'details': json.loads(details) if details else None,
                'created_at': created_at,
                'read': bool(read_status)
            })

        return notifications

    def add_user_notification(self, batch_id: str, notification_type: str, message: str, details: Dict = None):
        """Add a user notification"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        details_json = json.dumps(details, ensure_ascii=False) if details else None

        c.execute('''
        INSERT INTO user_notifications (batch_id, notification_type, message, details, created_at)
        VALUES (?, ?, ?, ?, ?)
        ''', (batch_id, notification_type, message, details_json, created_at))

        conn.commit()
        conn.close()

        # Also log the notification
        if notification_type in ['error', 'warning']:
            self._log_error(f"[USER NOTIFICATION] {message}", batch_id)
        else:
            self._log_info(f"[USER NOTIFICATION] {message}", batch_id)

    def mark_notifications_read(self, notification_ids: List[int] = None, batch_id: str = None):
        """Mark notifications as read"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        if notification_ids:
            # Mark specific notifications as read
            placeholders = ','.join('?' * len(notification_ids))
            c.execute(f'UPDATE user_notifications SET read_status = 1 WHERE id IN ({placeholders})', notification_ids)
        elif batch_id:
            # Mark all notifications for a batch as read
            c.execute('UPDATE user_notifications SET read_status = 1 WHERE batch_id = ?', (batch_id,))
        else:
            # Mark all notifications as read
            c.execute('UPDATE user_notifications SET read_status = 1')

        conn.commit()
        conn.close()

    def get_unread_notification_count(self, batch_id: str = None) -> int:
        """Get count of unread notifications"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        if batch_id:
            c.execute('SELECT COUNT(*) FROM user_notifications WHERE batch_id = ? AND read_status = 0', (batch_id,))
        else:
            c.execute('SELECT COUNT(*) FROM user_notifications WHERE read_status = 0')

        count = c.fetchone()[0]
        conn.close()
        return count

    def cleanup_old_notifications(self, days_old: int = 30):
        """Clean up old notifications"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('DELETE FROM user_notifications WHERE created_at < datetime("now", "-%d days")' % days_old)
        deleted_count = c.rowcount
        conn.commit()
        conn.close()

        self._log_info(f"Cleaned up {deleted_count} old notifications")

    def delete_batch_job(self, batch_id: str) -> bool:
        """Delete a batch job and all its associated analysis results (only if completed/failed/cancelled)"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        # Check if batch job exists and is deletable
        c.execute('''
        SELECT status FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        if not row:
            conn.close()
            return False

        current_status = row[0]
        if current_status in ['pending', 'processing']:
            conn.close()
            return False  # Cannot delete active jobs

        # Delete associated analysis results
        c.execute('''
        DELETE FROM analysis_results
        WHERE batch_id = ?
        ''', (batch_id,))

        # Delete batch job
        c.execute('''
        DELETE FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        conn.commit()
        conn.close()
        return True

    def get_batch_results(self, batch_id: str) -> List[Dict]:
        """Get individual file results for a specific batch with complete analysis data"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT filename, product_name, country, asin_count, total_sales, total_sales_volume,
               product_concentration, brand_concentration, seller_concentration, avg_price,
               avg_rating, new_product_count, created_at, raw_data
        FROM analysis_results
        WHERE batch_id = ?
        ORDER BY created_at
        ''', (batch_id,))

        rows = c.fetchall()
        conn.close()

        results = []
        for row in rows:
            result = {
                'filename': row[0],
                'product_name': row[1],
                'country': row[2],
                'asin_count': row[3],
                'total_sales': row[4],
                'total_sales_volume': row[5],
                'product_concentration': row[6],
                'brand_concentration': row[7],
                'seller_concentration': row[8],
                'avg_price': row[9],
                'avg_rating': row[10],
                'new_product_count': row[11],
                'created_at': row[12],
                'raw_data': row[13]
            }
            results.append(result)

        return results

    def create_combined_export(self, batch_id: str) -> BytesIO:
        """Create combined Excel export for all batch results"""
        try:
            # Get batch job information
            batch_job = self._get_batch_job(batch_id)
            if not batch_job:
                raise ValueError(f"Batch job {batch_id} not found")

            # Get batch results
            results = self.get_batch_results(batch_id)
            if not results:
                raise ValueError(f"No results found for batch job {batch_id}")

            # Create combined Excel file in memory
            buffer = BytesIO()

            with pd.ExcelWriter(buffer, engine='xlsxwriter') as writer:
                # Create summary sheet
                self._create_summary_sheet(writer, batch_job, results)

                # Create individual result sheets
                self._create_individual_result_sheets(writer, results)

                # Create combined data sheet
                self._create_combined_data_sheet(writer, results)

            buffer.seek(0)
            return buffer

        except Exception as e:
            safe_stderr_print(f"Error creating combined export for batch {batch_id}: {str(e)}")
            raise

    def _get_batch_job(self, batch_id: str) -> Optional[BatchJob]:
        """Get batch job details"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT batch_id, total_files, processed_files, status, user_keyword, user_country,
               created_at, started_at, completed_at, success_count, error_count
        FROM batch_jobs
        WHERE batch_id = ?
        ''', (batch_id,))

        row = c.fetchone()
        conn.close()

        if not row:
            return None

        return BatchJob(
            batch_id=row[0],
            total_files=row[1],
            processed_files=row[2],
            status=row[3],
            user_keyword=row[4],
            user_country=row[5],
            created_at=datetime.strptime(row[6], "%Y-%m-%d %H:%M:%S"),
            started_at=datetime.strptime(row[7], "%Y-%m-%d %H:%M:%S") if row[7] else None,
            completed_at=datetime.strptime(row[8], "%Y-%m-%d %H:%M:%S") if row[8] else None,
            success_count=row[9],
            error_count=row[10]
        )

    def _create_summary_sheet(self, writer, batch_job: BatchJob, results: List[Dict]):
        """Create summary sheet with batch job information"""
        summary_data = {
            '指标': ['批次ID', '产品关键词', '目标国家', '开始时间', '完成时间', '总文件数', '成功处理', '处理失败', '成功率'],
            '值': [
                batch_job.batch_id,
                batch_job.user_keyword,
                batch_job.user_country,
                batch_job.started_at.strftime("%Y-%m-%d %H:%M:%S") if batch_job.started_at else "N/A",
                batch_job.completed_at.strftime("%Y-%m-%d %H:%M:%S") if batch_job.completed_at else "N/A",
                batch_job.total_files,
                batch_job.success_count,
                batch_job.error_count,
                f"{(batch_job.success_count / batch_job.total_files * 100):.1f}%" if batch_job.total_files > 0 else "0%"
            ]
        }

        summary_df = pd.DataFrame(summary_data)
        summary_df.to_excel(writer, sheet_name='批量处理摘要', index=False)

    def _create_individual_result_sheets(self, writer, results: List[Dict]):
        """Create individual sheets for each file result with complete 32 dimensions"""
        for i, result in enumerate(results):
            # Create sheet name (Excel sheet names max 31 chars)
            filename = result['filename']
            # Remove all invalid Excel characters: [ ] : * ? / \
            sanitized_filename = filename.replace('[', '_').replace(']', '_').replace(':', '_').replace('*', '_').replace('?', '_').replace('/', '_').replace('\\', '_')
            sheet_name_base = f"结果_{i+1}_{sanitized_filename}"
            sheet_name = sheet_name_base[:28] if len(sheet_name_base) > 31 else sheet_name_base  # Ensure max 31 chars

            # Parse raw_data to get complete analysis data
            try:
                if result.get('raw_data'):
                    raw_data = json.loads(result['raw_data'])

                    # Extract values from raw_data (handle both direct values and nested dictionaries)
                    def get_value(key):
                        # Handle field name mapping for consistency
                        field_mapping = {
                            '总销售额': '月销售额',
                            '总销量': '月销量',
                            '总平均价格': '平均价格',
                            '总平均星级': '平均星级',
                            '中位销售额': '中位销售额',  # These fields may not exist in current data
                            '最大销售额': '最大销售额',
                            '最小销售额': '最小销售额',
                            '中位数销量': '中位数销量',
                            '最大销量': '最大销量',
                            '最小销量': '最小销量',
                            '中位上架天数': '中位上架天数'
                        }

                        # Try mapped field name first, then original
                        field_to_check = field_mapping.get(key, key)

                        if field_to_check in raw_data:
                            val = raw_data[field_to_check]
                            if isinstance(val, dict) and '0' in val:
                                return val['0']
                            return val
                        return None

                    # Create complete result data with available dimensions
                    result_data = {
                        '指标': [
                            'ASIN数量', '月销售额', '月销量', '中国卖家占比', 'FBA占比', 'FBM占比', 'AMZ占比',
                            '平均销售额', '中位销售额', '最大销售额', '最小销售额', '平均销量', '中位数销量',
                            '最大销量', '最小销量', '平均上架天数', '中位上架天数', '平均价格', '新品平均价格',
                            '平均星级', '新品平均星级', 'HHI', '商品集中度', '品牌集中度', '卖家集中度',
                            '新品平均销售额', '新品最大销售额', '新品最小销售额', '新品平均销量', '新品中位销量',
                            '新品最大销量', '新品最小销量'
                        ],
                        '值': [
                            get_value('ASIN数量'), get_value('总销售额'), get_value('总销量'), get_value('中国卖家占比'),
                            get_value('FBA占比'), get_value('FBM占比'), get_value('AMZ占比'), get_value('平均销售额'),
                            get_value('中位销售额'), get_value('最大销售额'), get_value('最小销售额'), get_value('平均销量'),
                            get_value('中位数销量'), get_value('最大销量'), get_value('最小销量'), get_value('平均上架天数'),
                            get_value('中位上架天数'), get_value('总平均价格'), get_value('新品平均价格'), get_value('总平均星级'),
                            get_value('新品平均星级'), get_value('HHI'), get_value('商品集中度'), get_value('品牌集中度'),
                            get_value('卖家集中度'), get_value('新品平均销售额'), get_value('新品最大销售额'),
                            get_value('新品最小销售额'), get_value('新品平均销量'), get_value('新品中位销量'),
                            get_value('新品最大销量'), get_value('新品最小销量')
                        ]
                    }
                else:
                    # Fallback to basic data if raw_data is not available
                    result_data = {
                        '指标': ['文件名', '产品名称', '国家', '错误信息'],
                        '值': [result['filename'], result['product_name'], result['country'], '原始数据不可用']
                    }
            except Exception as e:
                # Error handling
                result_data = {
                    '指标': ['文件名', '产品名称', '国家', '错误信息'],
                    '值': [result['filename'], result['product_name'], result['country'], f'数据解析错误: {str(e)}']
                }

            result_df = pd.DataFrame(result_data)
            result_df.to_excel(writer, sheet_name=sheet_name, index=False)

    def _create_combined_data_sheet(self, writer, results: List[Dict]):
        """Create combined data sheet with all 32 dimensions"""
        combined_data = []

        for result in results:
            # Start with basic information
            row_data = {
                '文件名': result['filename'],
                '产品名称': result['product_name'],
                '国家': result['country'],
                '分析时间': result['created_at']
            }

            # Parse raw_data to get complete analysis data
            try:
                if result.get('raw_data'):
                    raw_data = json.loads(result['raw_data'])

                    # Extract values from raw_data (handle both direct values and nested dictionaries)
                    def get_value(key):
                        # Handle field name mapping for consistency
                        field_mapping = {
                            '总销售额': '月销售额',
                            '总销量': '月销量',
                            '总平均价格': '平均价格',
                            '总平均星级': '平均星级',
                            '中位销售额': '中位销售额',
                            '最大销售额': '最大销售额',
                            '最小销售额': '最小销售额',
                            '中位数销量': '中位数销量',
                            '最大销量': '最大销量',
                            '最小销量': '最小销量',
                            '中位上架天数': '中位上架天数'
                        }

                        # Try mapped field name first, then original
                        field_to_check = field_mapping.get(key, key)

                        if field_to_check in raw_data:
                            val = raw_data[field_to_check]
                            if isinstance(val, dict) and '0' in val:
                                return val['0']
                            return val
                        return None

                    # Add all 32 dimensions to the row
                    dimensions = [
                        'ASIN数量', '月销售额', '月销量', '中国卖家占比', 'FBA占比', 'FBM占比', 'AMZ占比',
                        '平均销售额', '中位销售额', '最大销售额', '最小销售额', '平均销量', '中位数销量',
                        '最大销量', '最小销量', '平均上架天数', '中位上架天数', '平均价格', '新品平均价格',
                        '平均星级', '新品平均星级', 'HHI', '商品集中度', '品牌集中度', '卖家集中度',
                        '新品平均销售额', '新品最大销售额', '新品最小销售额', '新品平均销量', '新品中位销量',
                        '新品最大销量', '新品最小销量'
                    ]

                    for dim in dimensions:
                        row_data[dim] = get_value(dim)
                else:
                    # Add placeholder values if raw_data is not available
                    for dim in ['ASIN数量', '月销售额', '月销量', '中国卖家占比', 'FBA占比', 'FBM占比', 'AMZ占比',
                               '平均销售额', '中位销售额', '最大销售额', '最小销售额', '平均销量', '中位数销量',
                               '最大销量', '最小销量', '平均上架天数', '中位上架天数', '平均价格', '新品平均价格',
                               '平均星级', '新品平均星级', 'HHI', '商品集中度', '品牌集中度', '卖家集中度',
                               '新品平均销售额', '新品最大销售额', '新品最小销售额', '新品平均销量', '新品中位销量',
                               '新品最大销量', '新品最小销量']:
                        row_data[dim] = 'N/A'

            except Exception as e:
                # Add error information if parsing fails
                for dim in ['ASIN数量', '月销售额', '月销量', '中国卖家占比', 'FBA占比', 'FBM占比', 'AMZ占比',
                           '平均销售额', '中位销售额', '最大销售额', '最小销售额', '平均销量', '中位数销量',
                           '最大销量', '最小销量', '平均上架天数', '中位上架天数', '平均价格', '新品平均价格',
                           '平均星级', '新品平均星级', 'HHI', '商品集中度', '品牌集中度', '卖家集中度',
                           '新品平均销售额', '新品最大销售额', '新品最小销售额', '新品平均销量', '新品中位销量',
                           '新品最大销量', '新品最小销量']:
                    row_data[dim] = f'错误: {str(e)}'

            combined_data.append(row_data)

        combined_df = pd.DataFrame(combined_data)
        combined_df.to_excel(writer, sheet_name='汇总数据', index=False)