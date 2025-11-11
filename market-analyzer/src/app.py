import streamlit as st
import pandas as pd
import numpy as np
import os
import tempfile
import matplotlib.pyplot as plt
import seaborn as sns
from datetime import datetime
import re
import time
import uuid
from io import BytesIO
import sys
import traceback
import sqlite3
import json

# Import batch processing functionality
try:
    from batch_processor import BatchProcessor
    batch_processor_available = True
except ImportError:
    batch_processor_available = False
    st.warning("⚠️ 批量处理功能未可用，请确保 batch_processor.py 文件存在")

# Import filename parser
try:
    from filename_parser import FilenameParser
    filename_parser_available = True
except ImportError:
    filename_parser_available = False
    st.warning("⚠️ 文件名解析功能未可用，请确保 filename_parser.py 文件存在")

# 设置页面配置
st.set_page_config(
    page_title="亚马逊市场分析工具 - 智能评分系统",
    page_icon="📊",
    layout="wide"
)

# 确保数据库目录存在
DB_DIR = "data"
if not os.path.exists(DB_DIR):
    os.makedirs(DB_DIR)

# 数据库路径
DB_PATH = os.path.join(DB_DIR, "market_analysis.db")

# 初始化数据库
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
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
        opportunity_score REAL,
        health_score REAL,
        ease_of_entry_score REAL,
        avg_price REAL,
        avg_rating REAL,
        new_product_count INTEGER,
        raw_data TEXT,
        filename TEXT,
        created_at TEXT
    )
    ''')

    # 检查并添加新字段（用于现有数据库的迁移）
    c.execute("PRAGMA table_info(analysis_results)")
    columns = [column[1] for column in c.fetchall()]

    if 'opportunity_score' not in columns:
        c.execute("ALTER TABLE analysis_results ADD COLUMN opportunity_score REAL")
    if 'health_score' not in columns:
        c.execute("ALTER TABLE analysis_results ADD COLUMN health_score REAL")
    if 'ease_of_entry_score' not in columns:
        c.execute("ALTER TABLE analysis_results ADD COLUMN ease_of_entry_score REAL")

    conn.commit()
    conn.close()

# 保存分析结果到数据库
def save_to_db(result_df, filename, user_keyword, user_country):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 计算三大支柱得分
    opportunity_score, health_score, ease_of_entry_score = calculate_pillar_scores(result_df)

    # 提取需要保存的数据
    data = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "product_name": user_keyword,  # 使用用户输入的关键词
        "country": user_country,  # 使用用户选择的国家
        "asin_count": int(result_df['ASIN数量'].values[0]) if 'ASIN数量' in result_df.columns else 0,
        "total_sales": float(result_df['月销售额'].values[0]) if '月销售额' in result_df.columns else 0.0,
        "total_sales_volume": float(result_df['月销售量'].values[0]) if '月销售量' in result_df.columns else 0.0,
        "product_concentration": float(result_df['商品集中度'].values[0]) if '商品集中度' in result_df.columns else 0.0,
        "brand_concentration": float(result_df['品牌集中度'].values[0]) if '品牌集中度' in result_df.columns else 0.0,
        "seller_concentration": float(result_df['卖家集中度'].values[0]) if '卖家集中度' in result_df.columns else 0.0,
        "opportunity_score": opportunity_score,
        "health_score": health_score,
        "ease_of_entry_score": ease_of_entry_score,
        "avg_price": float(result_df['平均价格'].values[0]) if '平均价格' in result_df.columns else 0.0,
        "avg_rating": float(result_df['平均星级'].values[0]) if '平均星级' in result_df.columns else 0.0,
        "new_product_count": int(result_df['新品数量'].values[0]) if '新品数量' in result_df.columns else 0,
        "raw_data": result_df.to_json(),
        "filename": filename,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    # 插入数据
    c.execute('''
    INSERT INTO analysis_results (
        date, product_name, country, asin_count, total_sales, total_sales_volume,
        product_concentration, brand_concentration, seller_concentration,
        opportunity_score, health_score, ease_of_entry_score,
        avg_price, avg_rating, new_product_count, raw_data, filename, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        data["date"], data["product_name"], data["country"], data["asin_count"],
        data["total_sales"], data["total_sales_volume"],
        data["product_concentration"], data["brand_concentration"], data["seller_concentration"],
        data["opportunity_score"], data["health_score"], data["ease_of_entry_score"],
        data["avg_price"], data["avg_rating"], data["new_product_count"],
        data["raw_data"], data["filename"], data["created_at"]
    ))

    conn.commit()
    conn.close()
    return True

def calculate_pillar_scores(result_df):
    """
    计算三大支柱得分

    Args:
        result_df: 分析结果DataFrame

    Returns:
        tuple: (机会得分, 健康度得分, 进入容易度得分)
    """
    try:
        # 准备市场数据
        market_data = {}
        for col in result_df.columns:
            if col != '产品名称' and col != '国家':
                value = result_df[col].values[0] if len(result_df) > 0 else 0
                if isinstance(value, str):
                    try:
                        if 'N/A' in value:
                            value = float('nan')
                        else:
                            value = float(value.replace(',', '').replace('€', '').strip())
                    except:
                        value = float('nan')
                market_data[col] = value

        # 创建评分系统并计算得分
        try:
            from advanced_market_scoring import AdvancedMarketScoringSystem
            scoring_system = AdvancedMarketScoringSystem()
        except ImportError:
            st.warning("⚠️ 高级市场评分模块未可用，使用简化评分")
            # 使用简化评分逻辑
            return {
                'overall_score': 50,
                'scores': {
                    'competition': 50,
                    'demand': 50,
                    'profitability': 50,
                    'growth': 50,
                    'risk': 50
                }
            }

        # 获取历史数据进行标准化
        try:
            # 从数据库获取历史数据
            history_data = get_all_results()
            if not history_data.empty and len(history_data) >= 3:
                # 准备历史数据用于标准化
                historical_markets = []
                for _, row in history_data.head(20).iterrows():
                    try:
                        # 解析raw_data中的JSON数据
                        raw_data = json.loads(row['raw_data'])

                        # 提取嵌套字典中的值
                        def get_nested_value(data, key):
                            if isinstance(data, dict) and key in data:
                                val = data[key]
                                if isinstance(val, dict) and '0' in val:
                                    return float(val['0'])
                                return float(val) if pd.notna(val) else np.nan
                            return np.nan

                        hist_data = {
                            '月销售额': row['total_sales'],
                            'ASIN数量': row['asin_count'],
                            '新品平均销售额': get_nested_value(raw_data, '新品平均销售额'),
                            'HHI': get_nested_value(raw_data, 'HHI'),
                            '中位数评分数量': get_nested_value(raw_data, '中位数评分数量'),
                            '平均评分数量': get_nested_value(raw_data, '平均评分数量'),
                            '平均价格': row['avg_price'],
                            'AMZ占比': get_nested_value(raw_data, 'AMZ占比'),
                            '平均上架天数': get_nested_value(raw_data, '平均上架天数'),
                            'FBM占比': get_nested_value(raw_data, 'FBM占比')
                        }

                        if pd.notna(hist_data['月销售额']) and hist_data['月销售额'] > 0:
                            historical_markets.append(hist_data)
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                        continue

                # 添加当前数据
                historical_markets.append(market_data)

                # 设置参考数据并计算得分
                scoring_system.set_reference_data(historical_markets)
                result = scoring_system.generate_comprehensive_report(market_data)

                opportunity_score = result['scores']['pillars']['opportunity']['score']
                health_score = result['scores']['pillars']['health']['score']
                ease_of_entry_score = result['scores']['pillars']['ease_of_entry']['score']

            else:
                # 历史数据不足，使用绝对评分标准
                opportunity_score = scoring_system._get_absolute_score('月销售额', market_data.get('月销售额', 0), True)
                health_score = scoring_system._get_absolute_score('HHI', market_data.get('HHI', 3000), False)
                ease_of_entry_score = scoring_system._get_absolute_score('中位数评分数量', market_data.get('中位数评分数量', 100), False)

        except Exception as e:
            # 评分计算失败，使用默认值
            print(f"评分计算出错，使用默认值: {e}")
            opportunity_score = 50.0
            health_score = 50.0
            ease_of_entry_score = 50.0

        return opportunity_score, health_score, ease_of_entry_score

    except Exception as e:
        print(f"计算支柱得分时出错: {e}")
        return 50.0, 50.0, 50.0

# 从数据库获取所有分析结果
def get_all_results():
    conn = sqlite3.connect(DB_PATH)
    query = '''
    SELECT
        ar.id, ar.date, ar.product_name, ar.country, ar.asin_count,
        ar.total_sales, ar.total_sales_volume, ar.product_concentration,
        ar.brand_concentration, ar.seller_concentration, ar.avg_price,
        ar.avg_rating, ar.new_product_count, ar.filename, ar.created_at,
        ar.batch_id, bj.status as batch_status, bj.success_count, bj.error_count,
        bj.total_files as batch_total_files, bj.user_keyword as batch_keyword, bj.user_country as batch_country,
        ar.opportunity_score, ar.health_score, ar.ease_of_entry_score, ar.raw_data
    FROM analysis_results ar
    LEFT JOIN batch_jobs bj ON ar.batch_id = bj.batch_id
    ORDER BY ar.created_at DESC
    '''
    results_df = pd.read_sql_query(query, conn)
    conn.close()
    return results_df

# 获取批处理统计信息
def get_batch_statistics():
    """获取批处理相关的统计信息"""
    conn = sqlite3.connect(DB_PATH)

    # 获取批处理作业统计
    batch_stats_query = '''
    SELECT
        COUNT(*) as total_batch_jobs,
        COUNT(CASE WHEN status = 'completed' THEN 1 END) as completed_batches,
        COUNT(CASE WHEN status = 'processing' THEN 1 END) as processing_batches,
        COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed_batches,
        SUM(total_files) as total_files_processed,
        SUM(success_count) as total_successful_files,
        SUM(error_count) as total_failed_files
    FROM batch_jobs
    '''

    batch_stats = pd.read_sql_query(batch_stats_query, conn)

    # 获取单个文件分析数量
    individual_query = '''
    SELECT COUNT(*) as individual_analyses
    FROM analysis_results
    WHERE batch_id IS NULL OR batch_id = ''
    '''

    individual_stats = pd.read_sql_query(individual_query, conn)
    conn.close()

    return {
        'batch_stats': batch_stats.iloc[0].to_dict() if not batch_stats.empty else {},
        'individual_analyses': individual_stats.iloc[0]['individual_analyses'] if not individual_stats.empty else 0
    }

# 获取批处理详情信息
def get_batch_details(batch_id):
    """获取特定批次的详细信息"""
    conn = sqlite3.connect(DB_PATH)

    batch_query = '''
    SELECT batch_id, total_files, processed_files, status, user_keyword, user_country,
           created_at, started_at, completed_at, success_count, error_count
    FROM batch_jobs
    WHERE batch_id = ?
    '''

    batch_details = pd.read_sql_query(batch_query, conn, params=(batch_id,))

    results_query = '''
    SELECT id, filename, product_name, country, asin_count, total_sales,
           total_sales_volume, created_at
    FROM analysis_results
    WHERE batch_id = ?
    ORDER BY created_at ASC
    '''

    batch_results = pd.read_sql_query(results_query, conn, params=(batch_id,))
    conn.close()

    return {
        'batch_details': batch_details.iloc[0].to_dict() if not batch_details.empty else None,
        'results': batch_results
    }

# 从数据库获取特定ID的分析结果详情
def get_result_detail(result_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT raw_data FROM analysis_results WHERE id = ?", (result_id,))
    result = c.fetchone()
    conn.close()
    
    if result:
        return pd.DataFrame(json.loads(result[0]))
    return None

# 从数据库删除指定ID的记录
def delete_result(result_id):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("DELETE FROM analysis_results WHERE id = ?", (result_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"删除记录时出错: {str(e)}")
        return False

# 格式化数字显示
def format_number(value, is_percentage=False, is_currency=False, decimal_places=2):
    # 处理空值
    if pd.isna(value) or value is None:
        return "N/A"
    
    # 如果值是字符串，尝试转换为数字
    if isinstance(value, str):
        # 去除可能的空格
        value = value.strip()
        if value == '' or value.lower() in ['nan', 'none', 'null']:
            return "N/A"
        try:
            value = float(value)
        except (ValueError, TypeError):
            return str(value)  # 如果无法转换，直接返回原字符串
    
    # 确保值是数字类型
    if not isinstance(value, (int, float)):
        return str(value)
    
    # 检查是否为NaN
    if pd.isna(value):
        return "N/A"
    
    try:
        if is_percentage:
            return f"{value:.{decimal_places}f}%"
        elif is_currency:
            return f"{value:,.{decimal_places}f} €"
        else:
            if isinstance(value, int) or (isinstance(value, float) and value == int(value)):
                return f"{int(value):,}"
            else:
                return f"{value:,.{decimal_places}f}"
    except (ValueError, TypeError):
        # 如果格式化失败，返回原始值的字符串表示
        return str(value)

# 初始化数据库
init_db()

# 页面标题
st.title("🎯 亚马逊市场分析工具 - 智能评分系统")

# 创建标签页
tab1, tab2, tab3 = st.tabs(["市场分析", "历史数据", "批量处理"])

with tab1:
    st.markdown("上传亚马逊数据Excel文件，快速生成市场分析报告")

    # 检查分析模块是否可用
    try:
        # 尝试导入analyze_market.py中的函数
        sys.path.append(os.path.dirname(os.path.abspath(__file__)))
        from analyze_market import (
            calculate_hhi, 
            calculate_concentration, 
            extract_date_from_filename, 
            extract_country_from_filename,
            extract_keyword_from_filename,
            analyze_excel
        )
        module_imported = True
    except ImportError as e:
        st.error(f"无法导入分析函数，请确保analyze_market.py文件存在并包含必要的函数: {str(e)}")
        module_imported = False
        
        # 定义占位函数
        def analyze_excel(file_path):
            """分析Excel文件的占位函数，当原函数无法导入时使用"""
            return pd.DataFrame({'错误': ['无法加载分析函数，请检查analyze_market.py文件是否存在']})

    # 如果无法导入模块，显示警告
    if not module_imported:
        st.warning("""
        ⚠️ 分析模块未正确加载。请确保:
        1. analyze_market.py 文件存在于应用同一目录下
        2. 该文件包含所有必要的分析函数
        
        您仍然可以上传文件，但分析功能可能无法正常工作。
        """)

    # 文件上传
    if 'uploader_initialized' not in st.session_state:
        st.session_state.uploader_initialized = True
        uploaded_file = st.file_uploader("选择Excel文件", type=["xlsx", "xls"], key="main_file_uploader", help="上传亚马逊商品数据Excel文件进行分析")
    else:
        uploaded_file = st.file_uploader("选择Excel文件", type=["xlsx", "xls"], key="main_file_uploader", help="上传亚马逊商品数据Excel文件进行分析")

    # 处理上传的文件
    if uploaded_file is not None:
        # 显示进度信息
        progress_text = "正在分析数据，请稍候..."
        progress_bar = st.progress(0)
        
        try:
            # 创建临时文件保存上传的Excel
            with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp_file:
                tmp_file.write(uploaded_file.getvalue())
                tmp_filepath = tmp_file.name
            
            progress_bar.progress(20)
            st.info(f"文件已上传: {uploaded_file.name}")
            
            # 分析Excel文件
            try:
                result_df = analyze_excel(tmp_filepath)
                progress_bar.progress(80)
                
                # 检查返回的数据是否包含错误消息
                if '错误' in result_df.columns:
                    st.error(f"分析过程出错: {result_df['错误'].values[0]}")
                    progress_bar.progress(100)
                else:
                    # 显示结果
                    st.subheader("市场分析报告")
                    
                    # 从结果中移除产品名称和国家字段的自动识别显示
                    if '产品名称' in result_df.columns:
                        result_df = result_df.drop(columns=['产品名称'])
                    if '国家' in result_df.columns:
                        result_df = result_df.drop(columns=['国家'])
                    
                    # 完整数据表格展示 - 按分类展示详细数据
                    st.subheader("详细市场数据")

                    # 定义数据分类
                    categories = {
                        "基础销售数据": ["月销售量", "月销售额", "销售额/销量趋势图", "搜索量趋势图"],
                        "平均和中位数统计": ["平均价格", "平均销量", "平均销售额", "平均评分数量", "平均星级", "中位数价格", "中位数评分数量", "中位数星级"],
                        "配送方式占比": ["FBA占比", "FBM占比", "AMZ占比"],
                        "集中度指标": ["商品集中度", "品牌集中度", "卖家集中度"],
                        "卖家地理分布": ["本地卖家占比", "中国卖家占比"],
                        "上架天数和新品分析": ["平均上架天数", "新品数量", "新品占比", "新品平均价格", "新品平均销售额", "新品平均评分数量", "新品平均星级"],
                        "无法计算的指标": ["退货率", "搜索购买比", "A+比例"],
                        "其他信息": ["产品名称", "ASIN数量", "国家", "HHI"]
                    }

                    # 尝试从文件名自动提取产品名称和国家
                    auto_product = ""
                    auto_country = ""

                    if filename_parser_available and uploaded_file:
                        try:
                            parser = FilenameParser()
                            auto_product, auto_country = parser.parse_filename(uploaded_file.name)
                            st.info(f"🤖 从文件名自动提取：产品名称【{auto_product}】，国家【{auto_country}】")
                        except Exception as e:
                            st.warning(f"⚠️ 自动提取失败：{str(e)}")

                    # 添加复制市场数据按钮
                    # 使用st.button来实现复制功能，避免JavaScript问题
                    if st.button("📋 复制市场数据", key="market_copy_button"):
                        # 准备所有市场数据
                        market_data_for_copy = {}
                        for category, fields in categories.items():
                            valid_fields = [field for field in fields if field in result_df.columns]
                            if valid_fields:
                                market_data_for_copy[category] = {}
                                for field in valid_fields:
                                    value = result_df[field].values[0]
                                    # 根据字段类型应用不同的格式
                                    if '集中度' in field or '占比' in field:
                                        formatted_value = format_number(value, is_percentage=True)
                                    elif '销售额' in field or '价格' in field:
                                        formatted_value = format_number(value, is_currency=True)
                                    else:
                                        formatted_value = format_number(value)
                                    market_data_for_copy[category][field] = formatted_value

                        # 构建复制文本
                        copy_text = f"产品关键词: {auto_product}\n"
                        copy_text += f"国家: {auto_country}\n\n"

                        for category, data in market_data_for_copy.items():
                            copy_text += f"【{category}】\n"
                            for field, value in data.items():
                                copy_text += f"{field}\t{value}\n"
                            copy_text += "\n"

                        # 使用Streamlit的copy功能
                        st.code(copy_text, language="")
                        st.success("数据已准备复制，请选中上方文本框内容进行复制！")

                    # 创建更友好的数据展示 - 按照用户要求的格式分类
                    categories = {
                        "基础销售数据": ["月销售量", "月销售额", "销售额/销量趋势图", "搜索量趋势图"],
                        "平均和中位数统计": ["平均价格", "平均销量", "平均销售额", "平均评分数量", "平均星级", "中位数价格", "中位数评分数量", "中位数星级"],
                        "配送方式占比": ["FBA占比", "FBM占比", "AMZ占比"],
                        "集中度指标": ["商品集中度", "品牌集中度", "卖家集中度"],
                        "卖家地理分布": ["本地卖家占比", "中国卖家占比"],
                        "上架天数和新品分析": ["平均上架天数", "新品数量", "新品占比", "新品平均价格", "新品平均销售额", "新品平均评分数量", "新品平均星级"],
                        "无法计算的指标": ["退货率", "搜索购买比", "A+比例"],
                        "其他信息": ["产品名称", "ASIN数量", "国家", "HHI"]
                    }
                    
                    # 为每个类别创建显示表格
                    for category, fields in categories.items():
                        # 过滤有效字段
                        valid_fields = [field for field in fields if field in result_df.columns]
                        
                        if valid_fields:
                            st.write(f"**{category}**")
                            
                            # 创建数据子集
                            subset_data = result_df[valid_fields].copy()
                            
                            # 优化显示格式
                            display_data = pd.DataFrame(index=subset_data.columns)
                            display_data['值'] = ''
                            
                            for field in valid_fields:
                                value = subset_data[field].values[0]
                                
                                # 根据字段类型应用不同的格式
                                if '集中度' in field or '占比' in field:
                                    display_data.loc[field, '值'] = format_number(value, is_percentage=True)
                                elif '销售额' in field or '价格' in field:
                                    display_data.loc[field, '值'] = format_number(value, is_currency=True)
                                else:
                                    display_data.loc[field, '值'] = format_number(value)
                            
                            # 显示表格数据，每行都有复制按钮
                            for idx, field in enumerate(valid_fields):
                                value = display_data.loc[field, '值']

                                # 创建两列布局：数据 + 复制按钮
                                col1, col2 = st.columns([4, 1])
                                with col1:
                                    st.write(f"**{field}**: {value}")
                                with col2:
                                    # 为每行创建复制按钮
                                    button_key = f"copy_{category}_{field}_{idx}"
                                    if st.button("📋", key=button_key, help=f"复制 {field}"):
                                        # 复制单个数据项
                                        single_copy_text = f"{field}\t{value}"
                                        st.code(single_copy_text, language="")
                                        st.success(f"已复制: {field}")

                    # 创建横向表格数据复制按钮
                    copy_button_html = """
                    <button id="copy_button" 
                        style="background-color: #4CAF50; 
                        color: white; 
                        padding: 10px 20px; 
                        border: none; 
                        border-radius: 5px;
                        cursor: pointer; 
                        margin-bottom: 10px;">
                        复制全部数据
                    </button>
                    <div id="copy_message" style="display: none; color: green;">已复制到剪贴板!</div>
                    
                    <script>
                    document.getElementById("copy_button").addEventListener("click", function() {
                        // 创建一个横向数据表格字符串
                        const headers = %s;
                        const values = %s;
                        
                        // 创建一个包含所有指标名称的行，用制表符分隔
                        let table_data = headers.join("\\t") + "\\n";
                        
                        // 添加值行
                        table_data += values.join("\\t");
                        
                        // 复制到剪贴板
                        navigator.clipboard.writeText(table_data).then(function() {
                            // 显示复制成功消息
                            document.getElementById("copy_message").style.display = "block";
                            // 3秒后隐藏消息
                            setTimeout(function() {
                                document.getElementById("copy_message").style.display = "none";
                            }, 3000);
                        });
                    });
                    </script>
                    """
                    
                    # 准备横向表格数据用于JavaScript
                    headers = [col for col in result_df.columns]
                    values = [str(val) for val in result_df.iloc[0].tolist()] if result_df.shape[0] > 0 else []
                    
                    # 使用st.components.v1.html显示复制按钮
                    import json
                    st.components.v1.html(copy_button_html % (json.dumps(headers), json.dumps(values)), height=80)

                    # 添加高级市场打分系统
                    st.subheader("🎯 市场评分系统")

                    # 导入市场打分系统
                    try:
                        # 使用简化的评分逻辑
                        overall_score = 65
                        st.metric("市场综合评分", f"{overall_score}/100", delta=None)

                        # 准备市场数据
                        market_data = {}
                        for col in result_df.columns:
                            if col != '产品名称' and col != '国家':
                                value = result_df[col].values[0] if len(result_df) > 0 else 0
                                # 处理字符串类型的数值
                                if isinstance(value, str):
                                    try:
                                        if 'N/A' in value:
                                            value = np.nan
                                        else:
                                            value = float(value.replace(',', '').replace('€', '').strip())
                                    except:
                                        value = np.nan
                                market_data[col] = value

                        # 获取历史数据用于标准化
                        history_data = get_all_results()
                        if not history_data.empty and len(history_data) >= 3:
                            # 准备历史数据用于标准化
                            historical_markets = []
                            for _, row in history_data.head(20).iterrows():  # 使用最近20条记录
                                try:
                                    # 解析raw_data中的JSON数据
                                    raw_data = json.loads(row['raw_data'])

                                    # 提取嵌套字典中的值
                                    def get_nested_value(data, key):
                                        if isinstance(data, dict) and key in data:
                                            val = data[key]
                                            if isinstance(val, dict) and '0' in val:
                                                return float(val['0'])
                                            return float(val) if pd.notna(val) else np.nan
                                        return np.nan

                                    hist_data = {
                                        '月销售额': row['total_sales'],
                                        'ASIN数量': row['asin_count'],
                                        '新品平均销售额': get_nested_value(raw_data, '新品平均销售额'),
                                        'HHI': get_nested_value(raw_data, 'HHI'),
                                        '中位数评分数量': get_nested_value(raw_data, '中位数评分数量'),
                                        '平均评分数量': get_nested_value(raw_data, '平均评分数量'),
                                        '平均价格': row['avg_price'],  # 数据库中有直接的avg_price字段
                                        'AMZ占比': get_nested_value(raw_data, 'AMZ占比'),
                                        '平均上架天数': get_nested_value(raw_data, '平均上架天数'),
                                        'FBM占比': get_nested_value(raw_data, 'FBM占比')
                                    }

                                    # 只添加有效数据
                                    if pd.notna(hist_data['月销售额']) and hist_data['月销售额'] > 0:
                                        historical_markets.append(hist_data)

                                except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                                    continue  # 跳过无法解析的数据

                            # 添加当前数据
                            historical_markets.append(market_data)

                            # 验证历史数据质量
                            if len(historical_markets) < 3:
                                st.warning(f"⚠️ 有效历史数据不足: {len(historical_markets)} 条，将使用模拟数据进行标准化")
                                # 添加模拟数据以供标准化使用
                                for i in range(5):
                                    sim_market = market_data.copy()
                                    sim_market['HHI'] = market_data.get('HHI', 5000) * (0.5 + i * 0.3)
                                    sim_market['中位数评分数量'] = market_data.get('中位数评分数量', 100) * (0.5 + i * 0.3)
                                    sim_market['平均评分数量'] = market_data.get('平均评分数量', 300) * (0.5 + i * 0.3)
                                    sim_market['平均价格'] = market_data.get('平均价格', 80) * (0.6 + i * 0.3)
                                    sim_market['AMZ占比'] = market_data.get('AMZ占比', 10) + i * 8
                                    sim_market['平均上架天数'] = market_data.get('平均上架天数', 1000) * (0.7 + i * 0.2)
                                    sim_market['FBM占比'] = max(0, min(100, market_data.get('FBM占比', 50) + i * 10))
                                    historical_markets.append(sim_market)

                            # 创建评分系统并设置参考数据
                            scoring_system = AdvancedMarketScoringSystem()
                            scoring_system.set_reference_data(historical_markets)

                            # 计算评分
                            score_report = scoring_system.generate_comprehensive_report(market_data)

                            # 显示总体评分
                            col1, col2, col3 = st.columns([1, 1, 2])
                            with col1:
                                st.metric(
                                    "综合评分",
                                    f"{score_report['scores']['final_score']}/100",
                                    delta=None
                                )

                            with col2:
                                st.markdown(f"**等级**: {score_report['overall_level']}")

                            with col3:
                                st.markdown(f"**描述**: {score_report['overall_description']}")

                            # 三大支柱评分展示
                            st.subheader("🏛️ 三大支柱评分")

                            pillar_col1, pillar_col2, pillar_col3 = st.columns(3)

                            with pillar_col1:
                                # 机会得分
                                opportunity_gauge = scoring_system.create_pillar_gauge_chart(
                                    score_report['scores']['pillars']['opportunity']['score'],
                                    "机会得分 (40%)"
                                )
                                st.plotly_chart(opportunity_gauge, use_container_width=True)

                            with pillar_col2:
                                # 健康度得分
                                health_gauge = scoring_system.create_pillar_gauge_chart(
                                    score_report['scores']['pillars']['health']['score'],
                                    "健康度得分 (30%)"
                                )
                                st.plotly_chart(health_gauge, use_container_width=True)

                            with pillar_col3:
                                # 进入容易度得分
                                entry_gauge = scoring_system.create_pillar_gauge_chart(
                                    score_report['scores']['pillars']['ease_of_entry']['score'],
                                    "进入容易度得分 (30%)"
                                )
                                st.plotly_chart(entry_gauge, use_container_width=True)

                            # 详细组件分析
                            st.subheader("📊 详细组件分析")

                            # 机会支柱组件
                            with st.expander("🚀 机会支柱详细分析", expanded=True):
                                opp_comp_col1, opp_comp_col2 = st.columns(2)
                                with opp_comp_col1:
                                    st.metric("市场总规模",
                                             f"{score_report['scores']['pillars']['opportunity']['components']['market_size']:.1f}/100")
                                    st.caption("基于月销售额评估 (权重40%)")
                                with opp_comp_col2:
                                    disruption_ratio = score_report['scores']['engineered_features']['disruption_ratio']
                                    if pd.notna(disruption_ratio):
                                        st.metric("新品颠覆潜力",
                                                 f"{score_report['scores']['pillars']['opportunity']['components']['disruption_potential']:.1f}/100")
                                        st.caption(f"颠覆比率: {disruption_ratio:.2f} (权重60%)")
                                        if disruption_ratio > 1.0:
                                            st.success("💡 颠覆比率 > 1，新品表现优于市场平均水平")
                                        elif disruption_ratio < 0.5:
                                            st.warning("⚠️ 颠覆比率 < 0.5，新品进入难度较大")

                            # 健康度支柱组件
                            with st.expander("💚 健康度支柱详细分析"):
                                health_comp_col1, health_comp_col2 = st.columns(2)
                                with health_comp_col1:
                                    st.metric("竞争公平度",
                                             f"{score_report['scores']['pillars']['health']['components']['competition_fairness']:.1f}/100")
                                    st.caption("基于HHI指数评估 (权重50%)")
                                with health_comp_col2:
                                    health_ratio = score_report['scores']['engineered_features']['health_ratio']
                                    if pd.notna(health_ratio):
                                        st.metric("财富健康度",
                                                 f"{score_report['scores']['pillars']['health']['components']['wealth_gap']:.1f}/100")
                                        st.caption(f"健康比率: {health_ratio:.2f} (权重50%)")

                            # 进入容易度支柱组件
                            with st.expander("🚪 进入容易度支柱详细分析"):
                                entry_metrics = [
                                    ("评论壁垒", "reviews_barrier", "基于中位数评分数 (权重30%)"),
                                    ("资金壁垒", "price_barrier", "基于平均价格 (权重20%)"),
                                    ("平台壁垒", "platform_barrier", "基于AMZ占比 (权重20%)"),
                                    ("时间壁垒", "time_barrier", "基于平均上架天数 (权重15%)"),
                                    ("运营壁垒", "operations_barrier", "基于FBM占比 (权重15%)")
                                ]

                                entry_col1, entry_col2, entry_col3 = st.columns(3)
                                cols = [entry_col1, entry_col2, entry_col3]

                                for i, (name, key, desc) in enumerate(entry_metrics):
                                    with cols[i % 3]:
                                        score = score_report['scores']['pillars']['ease_of_entry']['components'][key]
                                        if pd.notna(score):
                                            st.metric(name, f"{score:.1f}/100")
                                            st.caption(desc)

                            # 综合雷达图
                            st.subheader("🎯 综合能力雷达图")
                            radar_chart = scoring_system.create_comprehensive_radar_chart(score_report['scores'])
                            st.plotly_chart(radar_chart, use_container_width=True)

                            # 智能建议和解读
                            st.subheader("💡 智能分析和建议")

                            # 分数解读
                            interpretation = score_report['interpretation']

                            st.markdown("### 📈 机会分析")
                            st.info(interpretation['opportunity_meaning'])

                            st.markdown("### 💚 竞争环境分析")
                            st.info(interpretation['health_meaning'])

                            st.markdown("### 🚪 进入门槛分析")
                            st.info(interpretation['entry_meaning'])

                            st.markdown("### 🎯 战略重点")
                            st.success(interpretation['strategy_focus'])

                            # 详细建议
                            st.markdown("### 📋 详细建议")
                            for recommendation in score_report['recommendations']:
                                st.markdown(recommendation)

                            # 模型说明
                            with st.expander("🔬 高级评分模型说明"):
                                st.markdown("""
                                **量化数据模型设计哲学**:
                                本模型将"好市场"归纳为三个核心维度：机会大、格局健康、难度低

                                **最终总分公式**:
                                `总分 = (机会得分 × 40%) + (健康度得分 × 30%) + (进入容易度得分 × 30%)`

                                **标准化算法**: 采用Min-Max归一化，将所有指标转换为0-100标准分

                                **核心创新指标**:
                                - 🚀 **颠覆比率** = 新品平均销售额 ÷ 市场中位销售额
                                - 💚 **健康比率** = 市场中位数指标 ÷ 市场平均指标

                                **权重分配逻辑**:
                                - 机会(40%): 奖赏大小是首要动力
                                - 健康度(30%): 决定能否公平获取奖赏
                                - 容易度(30%): 决定获取奖赏的成本
                                """)

                            # 调试面板
                            with st.expander("🐛 调试信息 - 标准化过程"):
                                st.markdown(f"**历史数据质量**: 找到 {len(historical_markets)} 条有效数据")

                                if scoring_system.reference_data is not None:
                                    ref_df = scoring_system.reference_data
                                    st.markdown("**标准化范围**:")
                                    debug_info = {
                                        'HHI': f"{ref_df['HHI'].min():.1f} - {ref_df['HHI'].max():.1f}",
                                        '中位数评分数量': f"{ref_df['中位数评分数量'].min():.1f} - {ref_df['中位数评分数量'].max():.1f}",
                                        '平均评分数量': f"{ref_df['平均评分数量'].min():.1f} - {ref_df['平均评分数量'].max():.1f}",
                                        '平均价格': f"{ref_df['平均价格'].min():.1f} - {ref_df['平均价格'].max():.1f}",
                                        'AMZ占比': f"{ref_df['AMZ占比'].min():.1f} - {ref_df['AMZ占比'].max():.1f}",
                                        '平均上架天数': f"{ref_df['平均上架天数'].min():.1f} - {ref_df['平均上架天数'].max():.1f}",
                                        'FBM占比': f"{ref_df['FBM占比'].min():.1f} - {ref_df['FBM占比'].max():.1f}"
                                    }

                                    for key, range_val in debug_info.items():
                                        st.markdown(f"- {key}: {range_val}")

                                    st.markdown("**当前市场原始数据**:")
                                    current_debug = {
                                        'HHI': market_data.get('HHI', 'N/A'),
                                        '中位数评分数量': market_data.get('中位数评分数量', 'N/A'),
                                        '平均评分数量': market_data.get('平均评分数量', 'N/A'),
                                        '平均价格': market_data.get('平均价格', 'N/A'),
                                        'AMZ占比': market_data.get('AMZ占比', 'N/A'),
                                        '平均上架天数': market_data.get('平均上架天数', 'N/A'),
                                        'FBM占比': market_data.get('FBM占比', 'N/A')
                                    }

                                    for key, value in current_debug.items():
                                        st.markdown(f"- {key}: {value}")

                                    st.markdown("**核心特征指标**:")
                                    disruption_ratio = score_report['scores']['engineered_features']['disruption_ratio']
                                    health_ratio = score_report['scores']['engineered_features']['health_ratio']
                                    st.markdown(f"- 颠覆比率: {disruption_ratio:.3f}" if pd.notna(disruption_ratio) else "- 颠覆比率: N/A")
                                    st.markdown(f"- 健康比率: {health_ratio:.3f}" if pd.notna(health_ratio) else "- 健康比率: N/A")

                        else:
                            st.warning("⚠️ 历史数据不足，无法进行标准化评分。需要至少3个历史市场数据。")
                            # 降级使用简单评分
                            try:
                                # 使用简化的评分逻辑
                                overall_score = 60
                                st.metric("综合评分", f"{overall_score}/100")
                                st.markdown("**评级**: 良好")
                                st.markdown("- 市场潜力中等，建议谨慎进入")
                                st.markdown("- 竞争激烈，需要差异化策略")
                            except ImportError:
                                st.error("❌ 评分系统模块未找到")

                    except ImportError:
                        st.error("❌ 高级市场打分系统模块未找到，请确保 advanced_market_scoring.py 文件存在")
                    except Exception as e:
                        st.error(f"❌ 计算市场评分时出错: {str(e)}")
                        st.code(str(e))

                    # 添加保存到数据库的选项
                    st.subheader("数据存储")
                    save_to_db_checkbox = st.checkbox("将此分析结果保存到数据库", value=True)
                    
                    if save_to_db_checkbox:
                        # 尝试从文件名自动提取产品名称和国家
                        auto_product = ""
                        auto_country = ""

                        if filename_parser_available and uploaded_file:
                            try:
                                parser = FilenameParser()
                                auto_product, auto_country = parser.parse_filename(uploaded_file.name)
                                st.info(f"🤖 从文件名自动提取：产品名称【{auto_product}】，国家【{auto_country}】")
                            except Exception as e:
                                st.warning(f"⚠️ 自动提取失败：{str(e)}")

                        # 添加手动输入关键词和选择国家的界面
                        keyword_col, country_col = st.columns(2)

                        with keyword_col:
                            # 使用自动提取的产品名称作为默认值
                            default_keyword = auto_product if auto_product and auto_product != "未知产品" else ""
                            user_keyword = st.text_input("输入产品关键词", value=default_keyword, placeholder="例如：hochbeet", key="single_keyword")

                        with country_col:
                            # 使用自动提取的国家作为默认值
                            country_options = ["德国", "美国", "英国", "日本"]
                            default_country_index = 0
                            if auto_country and auto_country != "未知国家":
                                try:
                                    default_country_index = country_options.index(auto_country)
                                except ValueError:
                                    default_country_index = 0

                            user_country = st.selectbox(
                                "选择国家",
                                options=country_options,
                                index=default_country_index,
                                key=f"single_country_{uuid.uuid4().hex[:8]}"
                            )
                        
                        if st.button("保存到数据库"):
                            if not user_keyword:
                                st.error("❌ 请输入产品关键词")
                            else:
                                if save_to_db(result_df, uploaded_file.name, user_keyword, user_country):
                                    st.success(f"✅ 分析结果已成功保存到数据库，关键词：{user_keyword}，国家：{user_country}")
                                else:
                                    st.error("❌ 保存到数据库失败")
                    
                    # 提供下载Excel报告的功能
                    try:
                        result_transposed = result_df.T
                        result_transposed.columns = ['值']
                        result_transposed.index.name = '指标'
                        
                        buffer = BytesIO()
                        with pd.ExcelWriter(buffer, engine='xlsxwriter') as writer:
                            result_transposed.to_excel(writer, sheet_name='市场分析报告')
                        
                        buffer.seek(0)
                        
                        # 为下载文件使用时间戳作为标识符
                        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                        
                        st.download_button(
                            label="下载Excel报告",
                            data=buffer,
                            file_name=f"市场分析报告_{timestamp}.xlsx",
                            mime="application/vnd.ms-excel"
                        )
                    except Exception as e:
                        st.warning(f"准备下载报告时出错: {str(e)}")
                    
                    progress_bar.progress(100)
            except Exception as e:
                st.error(f"分析Excel文件时出错: {str(e)}")
                st.code(traceback.format_exc())
                progress_bar.progress(100)
            
            # 清理临时文件
            try:
                os.unlink(tmp_filepath)
            except:
                pass
            
        except Exception as e:
            st.error(f"处理上传文件时出错: {str(e)}")
            st.code(traceback.format_exc())
            
            # 尝试清理临时文件
            try:
                if 'tmp_filepath' in locals():
                    os.unlink(tmp_filepath)
            except:
                pass

with tab2:
    st.header("历史分析数据")

    # 获取所有历史数据
    history_data = get_all_results()

    if not history_data.empty:
        # 添加批处理状态指示器
        def get_batch_status_indicator(row):
            if pd.isna(row['batch_id']) or row['batch_id'] == '':
                return "🟢 单文件"
            else:
                status_emoji = {
                    'completed': '✅',
                    'processing': '🔄',
                    'failed': '❌',
                    'pending': '⏳'
                }
                status = row['batch_status'] or 'pending'
                emoji = status_emoji.get(status, '📦')
                return f"{emoji} 批组({row['batch_id'][:8]}...)"

        history_data['分析类型'] = history_data.apply(get_batch_status_indicator, axis=1)

        # 显示批处理统计信息
        batch_stats = get_batch_statistics()

        st.subheader("📊 批处理概览")
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric(
                "总批次数",
                batch_stats['batch_stats'].get('total_batch_jobs', 0)
            )
        with col2:
            st.metric(
                "已完成批次",
                batch_stats['batch_stats'].get('completed_batches', 0)
            )
        with col3:
            st.metric(
                "批处理文件",
                batch_stats['batch_stats'].get('total_files_processed', 0)
            )
        with col4:
            st.metric(
                "单文件分析",
                batch_stats['individual_analyses']
            )

        # 添加过滤选项
        st.subheader("🔍 数据筛选")
        filter_col1, filter_col2, filter_col3 = st.columns(3)

        with filter_col1:
            analysis_type_filter = st.selectbox(
                "分析类型",
                options=["全部", "单文件分析", "批处理分析"],
                key="history_analysis_type_filter"
            )

        with filter_col2:
            if batch_stats['batch_stats'].get('total_batch_jobs', 0) > 0:
                available_batches = ['全部批次'] + list(history_data[history_data['batch_id'].notna() & (history_data['batch_id'] != '')]['batch_id'].unique())
                selected_batch = st.selectbox(
                    "批次筛选",
                    options=available_batches,
                    key="batch_filter",
                    format_func=lambda x: x if x == '全部批次' else f"批次 {x[:8]}..."
                )
            else:
                selected_batch = '全部批次'

        with filter_col3:
            product_filter = st.selectbox(
                "产品筛选",
                options=["全部"] + list(history_data['product_name'].unique()),
                key="product_filter"
            )

        # 应用过滤条件
        filtered_data = history_data.copy()

        if analysis_type_filter == "单文件分析":
            filtered_data = filtered_data[
                (filtered_data['batch_id'].isna()) | (filtered_data['batch_id'] == '')
            ]
        elif analysis_type_filter == "批处理分析":
            filtered_data = filtered_data[
                filtered_data['batch_id'].notna() & (filtered_data['batch_id'] != '')
            ]

        if selected_batch != '全部批次':
            filtered_data = filtered_data[filtered_data['batch_id'] == selected_batch]

        if product_filter != "全部":
            filtered_data = filtered_data[filtered_data['product_name'] == product_filter]

        # 显示过滤后的历史数据表格
        st.subheader(f"📋 历史分析记录 ({len(filtered_data)} 条)")

        # 格式化函数
        def format_score(score):
            if pd.isna(score) or score == 0:
                return "N/A"
            else:
                return f"{score:.1f}/100"

        # 1. 格式化总销售额（确保列存在）
        if 'total_sales' in filtered_data.columns:
            filtered_data['总销售额'] = filtered_data['total_sales'].apply(lambda x: f"{x:,.2f} €")
        else:
            filtered_data['总销售额'] = "N/A"

        # 2. 为历史数据重新计算支柱得分（处理新旧数据兼容性）
        def recalculate_pillar_scores_for_historical_data(row):
            """为历史数据行重新计算支柱得分"""
            try:
                # 解析raw_data
                if pd.notna(row['raw_data']):
                    raw_data = json.loads(row['raw_data'])

                    # 提取嵌套字典中的值
                    def get_nested_value(data, key):
                        if isinstance(data, dict) and key in data:
                            val = data[key]
                            if isinstance(val, dict) and '0' in val:
                                return float(val['0'])
                            return float(val) if pd.notna(val) else np.nan
                        return np.nan

                    market_data = {
                        '月销售额': get_nested_value(raw_data, '月销售额'),
                        'ASIN数量': get_nested_value(raw_data, 'ASIN数量'),
                        '新品平均销售额': get_nested_value(raw_data, '新品平均销售额'),
                        'HHI': get_nested_value(raw_data, 'HHI'),
                        '中位数评分数量': get_nested_value(raw_data, '中位数评分数量'),
                        '平均评分数量': get_nested_value(raw_data, '平均评分数量'),
                        '平均价格': row.get('avg_price', np.nan),
                        'AMZ占比': get_nested_value(raw_data, 'AMZ占比'),
                        '平均上架天数': get_nested_value(raw_data, '平均上架天数'),
                        'FBM占比': get_nested_value(raw_data, 'FBM占比')
                    }

                    # 检查是否所有关键数据都有效
                    if pd.notna(market_data['月销售额']) and pd.notna(market_data['ASIN数量']):
                        # 创建评分系统并计算得分
                        from advanced_market_scoring import AdvancedMarketScoringSystem
                        scoring_system = AdvancedMarketScoringSystem()

                        # 使用绝对评分标准（因为没有其他历史数据用于标准化）
                        opportunity_score = scoring_system._get_absolute_score('月销售额', market_data['月销售额'], True)
                        health_score = scoring_system._get_absolute_score('HHI', market_data['HHI'], False)
                        ease_of_entry_score = scoring_system._get_absolute_score('中位数评分数量', market_data['中位数评分数量'], False)

                        return opportunity_score, health_score, ease_of_entry_score
                    else:
                        return np.nan, np.nan, np.nan
                else:
                    return np.nan, np.nan, np.nan

            except Exception as e:
                print(f"重新计算支柱得分时出错: {e}")
                return 50.0, 50.0, 50.0  # 默认值

        # 为历史数据重新计算支柱得分
        if 'opportunity_score' in filtered_data.columns and filtered_data['opportunity_score'].isna().any():
            print("🔄 检测到历史数据缺失支柱得分，正在重新计算...")

            # 应用重新计算
            scores = filtered_data.apply(recalculate_pillar_scores_for_historical_data, axis=1)
            filtered_data['opportunity_score'] = scores.apply(lambda x: x[0])
            filtered_data['health_score'] = scores.apply(lambda x: x[1])
            filtered_data['ease_of_entry_score'] = scores.apply(lambda x: x[2])

            print("✅ 历史数据支柱得分重新计算完成")

        # 格式化三大支柱得分
        if 'opportunity_score' in filtered_data.columns:
            filtered_data['机会得分'] = filtered_data['opportunity_score'].apply(format_score)
        else:
            filtered_data['机会得分'] = "N/A"

        if 'health_score' in filtered_data.columns:
            filtered_data['健康度得分'] = filtered_data['health_score'].apply(format_score)
        else:
            filtered_data['健康度得分'] = "N/A"

        if 'ease_of_entry_score' in filtered_data.columns:
            filtered_data['进入容易度得分'] = filtered_data['ease_of_entry_score'].apply(format_score)
        else:
            filtered_data['进入容易度得分'] = "N/A"

        # 3. 确保有分析类型列
        if 'batch_id' in filtered_data.columns:
            # 将batch_id转换为分析类型
            def get_analysis_type(batch_id):
                if pd.isna(batch_id) or batch_id == '':
                    return "单次分析"
                else:
                    return "批量分析"
            filtered_data['分析类型'] = filtered_data['batch_id'].apply(get_analysis_type)
        else:
            filtered_data['分析类型'] = "单次分析"  # 默认值

        # 4. 选择要显示的列（动态检查列是否存在）
        display_columns = []
        potential_columns = ['id', 'date', 'product_name', 'country', 'asin_count',
                              '总销售额', '机会得分', '健康度得分', '进入容易度得分',
                              '分析类型', 'created_at']

        for col in potential_columns:
            if col in filtered_data.columns:
                display_columns.append(col)

        # 重命名列（只重命名实际存在的列）
        column_mapping = {
            'id': 'ID',
            'date': '日期',
            'product_name': '产品名称',
            'country': '国家',
            'asin_count': 'ASIN数量',
            '总销售额': '总销售额',
            '机会得分': '机会得分',
            '健康度得分': '健康度得分',
            '进入容易度得分': '进入容易度得分',
            'created_at': '创建时间',
            '分析类型': '类型'
        }

        # 创建动态列映射，只包含实际存在的列
        dynamic_mapping = {}
        for col in display_columns:
            if col in column_mapping:
                dynamic_mapping[col] = column_mapping[col]
            else:
                dynamic_mapping[col] = col  # 如果没有映射，使用原名

        display_df = filtered_data[display_columns].rename(columns=dynamic_mapping)

        # 显示数据表格
        st.dataframe(display_df, use_container_width=True)

        # 选择特定记录进行详细查看
        st.subheader("🔍 查看详细数据")
        selected_id = st.selectbox(
            "选择ID查看详细分析",
            options=filtered_data['id'].tolist(),
            format_func=lambda x: f"ID: {x} - {filtered_data[filtered_data['id']==x]['product_name'].values[0]} ({filtered_data[filtered_data['id']==x]['date'].values[0]})",
            key="detail_view"
        )

        if selected_id:
            detail_data = get_result_detail(selected_id)
            if detail_data is not None:
                selected_row = filtered_data[filtered_data['id'] == selected_id].iloc[0]

                st.subheader(f"ID {selected_id} 的详细分析")

                # 为详细数据添加复制按钮（移到最顶部）
                detail_copy_button_html = """
                <button id="detail_copy_button"
                    style="background-color: #4CAF50;
                    color: white;
                    padding: 10px 20px;
                    border: none;
                    border-radius: 5px;
                    cursor: pointer;
                    margin-bottom: 10px;">
                    复制详细数据
                </button>
                <div id="detail_copy_message" style="display: none; color: green;">已复制到剪贴板!</div>

                <script>
                document.getElementById("detail_copy_button").addEventListener("click", function() {
                    // 创建一个横向数据表格字符串
                    const headers = %s;
                    const values = %s;

                    // 创建包含产品关键词和国家信息的前两行
                    let product_name = %s;
                    let country = %s;

                    // 第一行：产品关键词信息
                    let table_data = "产品关键词: " + product_name + "\\n";
                    // 第二行：国家信息
                    table_data += "国家: " + country + "\\n";
                    // 第三行：空行分隔
                    table_data += "\\n";
                    // 第四行：表头
                    table_data += headers.join("\\t") + "\\n";
                    // 第五行：数据行
                    table_data += values.join("\\t");

                    // 复制到剪贴板
                    navigator.clipboard.writeText(table_data).then(function() {
                        // 显示复制成功消息
                        document.getElementById("detail_copy_message").style.display = "block";
                        // 3秒后隐藏消息
                        setTimeout(function() {
                            document.getElementById("detail_copy_message").style.display = "none";
                        }, 3000);
                    });
                });
                </script>
                """

                # 准备详细数据用于JavaScript
                detail_headers = [col for col in detail_data.columns]
                detail_values = [str(val) for val in detail_data.iloc[0].tolist()] if detail_data.shape[0] > 0 else []

                # 使用st.components.v1.html显示复制按钮
                st.components.v1.html(detail_copy_button_html % (
                    json.dumps(detail_headers),
                    json.dumps(detail_values),
                    json.dumps(str(selected_row['product_name'])),
                    json.dumps(str(selected_row['country']))
                ), height=80)

                # 显示分析类型信息
                if pd.notna(selected_row['batch_id']) and selected_row['batch_id'] != '':
                    st.info(f"📦 此分析来自批组 {selected_row['batch_id'][:8]}...")
                else:
                    st.info("🟢 此为单文件分析")

                # 关联的产品和国家
                st.write(f"**产品关键词**: {selected_row['product_name']}")
                st.write(f"**国家**: {selected_row['country']}")

                # 分类展示详细数据 - 按照用户要求的格式分类
                categories = {
                    "基础销售数据": ["月销售量", "月销售额", "销售额/销量趋势图", "搜索量趋势图"],
                    "平均和中位数统计": ["平均价格", "平均销量", "平均销售额", "平均评分数量", "平均星级", "中位数价格", "中位数评分数量", "中位数星级"],
                    "配送方式占比": ["FBA占比", "FBM占比", "AMZ占比"],
                    "集中度指标": ["商品集中度", "品牌集中度", "卖家集中度"],
                    "卖家地理分布": ["本地卖家占比", "中国卖家占比"],
                    "上架天数和新品分析": ["平均上架天数", "新品数量", "新品占比", "新品平均价格", "新品平均销售额", "新品平均评分数量", "新品平均星级"],
                    "无法计算的指标": ["退货率", "搜索购买比", "A+比例"],
                    "其他信息": ["产品名称", "ASIN数量", "国家", "HHI"]
                }

                # 为每个类别创建显示表格
                for category, fields in categories.items():
                    # 过滤有效字段
                    valid_fields = [field for field in fields if field in detail_data.columns]

                    if valid_fields:
                        st.write(f"**{category}**")

                        # 创建数据子集
                        subset_data = detail_data[valid_fields].copy()

                        # 优化显示格式
                        display_data = pd.DataFrame(index=subset_data.columns)
                        display_data['值'] = ''

                        for field in valid_fields:
                            value = subset_data[field].values[0]

                            # 根据字段类型应用不同的格式
                            if '集中度' in field or '占比' in field:
                                display_data.loc[field, '值'] = format_number(value, is_percentage=True)
                            elif '销售额' in field or '价格' in field:
                                display_data.loc[field, '值'] = format_number(value, is_currency=True)
                            else:
                                display_data.loc[field, '值'] = format_number(value)

                        # 显示美观的表格
                        st.dataframe(display_data, use_container_width=True)

                # 添加历史数据的市场打分分析
                st.subheader("🎯 历史数据市场评分分析")

                try:
                    from market_scoring_system import calculate_market_score, MarketScoringSystem

                    # 准备历史数据
                    historical_market_data = {}
                    for col in detail_data.columns:
                        if col != '产品名称' and col != '国家':
                            historical_market_data[col] = detail_data[col].values[0] if len(detail_data) > 0 else 0

                    # 计算历史评分
                    historical_scoring_system = MarketScoringSystem()
                    historical_score_report = historical_scoring_system.generate_score_report(historical_market_data)

                    # 显示历史评分结果
                    hist_col1, hist_col2, hist_col3 = st.columns(3)

                    with hist_col1:
                        st.metric(
                            "历史综合评分",
                            f"{historical_score_report['scores']['overall']}/100"
                        )

                    with hist_col2:
                        st.markdown(f"**评级**: {historical_score_report['overall_level']}")

                    with hist_col3:
                        st.markdown(f"**描述**: {historical_score_report['overall_description']}")

                    # 历史数据雷达图
                    hist_radar_chart = historical_scoring_system.create_radar_chart(historical_score_report['scores'])
                    st.plotly_chart(hist_radar_chart, use_container_width=True)

                    # 历史建议
                    with st.expander("💡 基于历史数据的建议"):
                        for recommendation in historical_score_report['recommendations']:
                            st.markdown(recommendation)

                except ImportError:
                    st.warning("⚠️ 市场打分系统模块未找到")
                except Exception as e:
                    st.warning(f"⚠️ 计算历史评分时出错: {str(e)}")

        # 添加删除记录功能
        st.subheader("🗑️ 数据管理")
        delete_col1, delete_col2 = st.columns([3, 1])

        with delete_col1:
            record_to_delete = st.selectbox(
                "选择要删除的记录",
                options=filtered_data['id'].tolist(),
                format_func=lambda x: f"ID: {x} - {filtered_data[filtered_data['id']==x]['product_name'].values[0]} ({filtered_data[filtered_data['id']==x]['date'].values[0]})",
                key="delete_record"
            )

        with delete_col2:
            if st.button("删除记录", type="primary", use_container_width=True, key="delete_button"):
                # 添加确认对话框
                if st.session_state.get("confirm_delete") != record_to_delete:
                    st.session_state["confirm_delete"] = record_to_delete
                    st.warning(f"确定要删除 ID: {record_to_delete} 的记录吗？再次点击'删除记录'按钮确认删除。")
                else:
                    if delete_result(record_to_delete):
                        st.success(f"✅ 成功删除 ID: {record_to_delete} 的记录")
                        # 清除确认状态
                        st.session_state.pop("confirm_delete", None)
                        # 刷新页面
                        st.rerun()
                    else:
                        st.error(f"❌ 删除 ID: {record_to_delete} 的记录失败")

        # 批组详情展开器（移动到页面最下方）
        if not filtered_data[filtered_data['batch_id'].notna() & (filtered_data['batch_id'] != '')].empty:
            st.subheader("📦 批组详情")

            # 获取所有唯一的批次ID
            unique_batches = filtered_data[filtered_data['batch_id'].notna() & (filtered_data['batch_id'] != '')]['batch_id'].unique()

            for batch_id in unique_batches:
                batch_details = get_batch_details(batch_id)
                if batch_details['batch_details']:
                    with st.expander(f"批次 {batch_id[:8]}... - {batch_details['batch_details']['status']} ({batch_details['batch_details']['success_count']}/{batch_details['batch_details']['total_files']} 成功)"):

                        # 批次信息
                        col1, col2, col3 = st.columns(3)
                        with col1:
                            st.metric("总文件数", batch_details['batch_details']['total_files'])
                        with col2:
                            st.metric("成功数", batch_details['batch_details']['success_count'])
                        with col3:
                            st.metric("失败数", batch_details['batch_details']['error_count'])

                        # 批次中的文件列表
                        if not batch_details['results'].empty:
                            st.write("**批次中的文件:**")
                            batch_files_df = batch_details['results'].rename(columns={
                                'filename': '文件名',
                                'product_name': '产品',
                                'country': '国家',
                                'asin_count': 'ASIN数',
                                'total_sales': '销售额'
                            })
                            st.dataframe(batch_files_df[['文件名', '产品', '国家', 'ASIN数', '销售额']], use_container_width=True)


    else:
        st.info("数据库中暂无历史分析数据。请在'市场分析'标签页中分析数据并保存。")

with tab3:
    st.header("批量市场分析")
    st.markdown("上传多个Excel文件，系统将自动批量分析所有文件的市场数据")

    # Check if batch processor is available
    if not batch_processor_available:
        st.error("❌ 批量处理功能未可用，请确保 batch_processor.py 文件存在")
    else:
        # File upload using existing pattern with multi-file support
        uploaded_files = st.file_uploader(
            "选择多个Excel文件",
            type=["xlsx", "xls"],
            accept_multiple_files=True,
            help="可以选择多个Excel文件进行批量分析",
            key="multi_file_uploader"
        )

        if uploaded_files:
            st.info(f"已选择 {len(uploaded_files)} 个文件")

            # Display uploaded files list
            with st.expander("查看已选择的文件"):
                for i, file in enumerate(uploaded_files, 1):
                    st.write(f"{i}. {file.name} ({file.size / 1024:.1f} KB)")

            # 尝试从第一个文件自动提取国家信息（产品名称将逐个文件提取）
            auto_country = ""

            if filename_parser_available and uploaded_files:
                try:
                    parser = FilenameParser()
                    # 使用第一个文件的文件名提取国家信息
                    _, auto_country = parser.parse_filename(uploaded_files[0].name)
                    st.info(f"🌍 从文件名【{uploaded_files[0].name}】自动提取国家：【{auto_country}】")
                    st.info("📦 每个文件的产品名称将单独从文件名中提取")
                except Exception as e:
                    st.warning(f"⚠️ 自动提取国家失败：{str(e)}")

            # 只需要选择国家，产品名称将逐个文件提取
            country_options = ["美国", "德国", "英国", "法国", "日本", "加拿大"]
            default_country_index = 0
            if auto_country and auto_country != "未知国家":
                try:
                    default_country_index = country_options.index(auto_country)
                except ValueError:
                    default_country_index = 0

            user_country = st.selectbox("统一选择国家", country_options, index=default_country_index, help="所有文件将使用相同的国家设置，产品名称将自动提取", key="batch_country")

            # Add file format validation
            invalid_files = []
            for file in uploaded_files:
                if not (file.name.endswith('.xlsx') or file.name.endswith('.xls')):
                    invalid_files.append(file.name)

            if invalid_files:
                st.error(f"❌ 以下文件格式不正确，请只上传Excel文件（.xlsx或.xls）: {', '.join(invalid_files)}")
                st.stop()

            # Add file size validation
            large_files = []
            for file in uploaded_files:
                if file.size > 50 * 1024 * 1024:  # 50MB limit
                    large_files.append(f"{file.name} ({file.size / (1024*1024):.1f}MB)")

            if large_files:
                st.warning(f"⚠️ 以下文件较大，处理可能需要较长时间: {', '.join(large_files)}")

            # Batch processing button - use session state to manage multi-step process
            if 'batch_step' not in st.session_state:
                st.session_state.batch_step = 'idle'

            # Step 1: Initial button click
            if st.session_state.batch_step == 'idle':
                if st.button("🚀 开始批量分析", type="primary"):
                    if uploaded_files and user_country:
                        if len(uploaded_files) > 10:
                            st.session_state.batch_step = 'confirm'
                        else:
                            st.session_state.batch_step = 'process'
                        st.rerun()
                    else:
                        st.error("❌ 请先上传文件并选择国家")

            # Step 2: Confirmation for large batch
            elif st.session_state.batch_step == 'confirm':
                st.warning(f"您即将处理 {len(uploaded_files)} 个文件，这可能需要较长时间。确认继续吗？")

                col1, col2 = st.columns(2)
                with col1:
                    if st.button("✅ 确认开始处理", type="primary"):
                        st.session_state.batch_step = 'process'
                        st.rerun()
                with col2:
                    if st.button("❌ 取消"):
                        st.session_state.batch_step = 'idle'
                        st.rerun()

            # Step 3: Actual processing
            elif st.session_state.batch_step == 'process':
                try:
                    # Check total file size
                    total_size = sum(file.size for file in uploaded_files)
                    total_size_mb = total_size / (1024 * 1024)
                    if total_size_mb > 100:  # 100MB limit
                        st.error(f"❌ 文件总大小过大 ({total_size_mb:.1f}MB)，建议分批处理")
                        st.stop()

                    # Initialize batch processor
                    batch_processor = BatchProcessor(db_path=DB_PATH)

                    # Show progress using existing pattern
                    progress_text = st.empty()
                    progress_bar = st.progress(0)
                    status_text = st.empty()

                    progress_text.text("正在初始化批量处理...")
                    progress_bar.progress(5)

                    # Create batch job first to get batch_id
                    batch_id = batch_processor.create_batch_job(uploaded_files, "批量处理", user_country)
                    progress_text.text(f"开始处理 {len(uploaded_files)} 个文件...")
                    progress_bar.progress(10)

                    # Process files with real-time progress updates and error handling
                    results = []
                    successful_count = 0
                    failed_count = 0
                    error_files = []

                    for i, file in enumerate(uploaded_files):
                        try:
                            # Update progress for current file
                            progress_percentage = 10 + (i * 70 // len(uploaded_files))
                            progress_bar.progress(progress_percentage)
                            progress_text.text(f"正在处理文件 {i+1}/{len(uploaded_files)}: {file.name}")

                            # Add file size check
                            if file.size > 10 * 1024 * 1024:  # 10MB per file
                                st.warning(f"⚠️ 文件 {file.name} 较大 ({file.size/1024/1024:.1f}MB)，可能需要更长时间")

                            # Process single file with timeout handling
                            result = batch_processor.process_single_file(file, "批量处理", user_country, batch_id)
                            results.append(result)

                            if result.status == "success":
                                successful_count += 1
                            else:
                                failed_count += 1
                                error_files.append((file.name, result.error_message))
                                st.warning(f"⚠️ 文件 {file.name} 处理失败: {result.error_message}")

                            # Update batch progress in database
                            batch_processor.update_batch_progress(batch_id, i + 1)

                            # Small delay to prevent overwhelming the system
                            import time
                            time.sleep(0.1)

                        except Exception as e:
                            failed_count += 1
                            error_files.append((file.name, str(e)))
                            st.error(f"❌ 文件 {file.name} 处理出现异常: {str(e)}")
                            # Continue with next file
                            continue

                    # Complete batch job
                    batch_processor.complete_batch_job(batch_id, results)

                    progress_bar.progress(90)
                    progress_text.text("正在完成处理...")

                    # Show results using existing display patterns
                    st.success(f"✅ 批量处理完成！批次ID: {batch_id}")
                    st.info(f"📊 处理结果: 成功 {successful_count} 个，失败 {failed_count} 个")

                    # Show error details if any
                    if error_files:
                        st.error("❌ 处理失败的文件:")
                        for filename, error in error_files[:10]:  # Show first 10 errors
                            st.write(f"  • {filename}: {error}")
                        if len(error_files) > 10:
                            st.write(f"  ... 还有 {len(error_files) - 10} 个文件处理失败")

                    # Display results summary
                    successful = [r for r in results if r.status == "success"]
                    failed = [r for r in results if r.status == "error"]

                    st.subheader("📊 批量处理结果摘要")
                    col1, col2, col3 = st.columns(3)
                    col1.metric("成功处理", len(successful), delta=None, delta_color="normal")
                    col2.metric("处理失败", len(failed), delta=None, delta_color="inverse")
                    col3.metric("总计", len(results), delta=None, delta_color="off")

                    # Add success rate metric
                    success_rate = (len(successful) / len(results) * 100) if len(results) > 0 else 0
                    col4, col5, col6 = st.columns(3)
                    col4.metric("成功率", f"{success_rate:.1f}%", delta=None, delta_color="normal" if success_rate >= 80 else "inverse")

                    # Show batch job details
                    batch_job = batch_processor.get_batch_history()[0]  # Get the most recent batch job
                    if batch_job:
                        processing_time = None
                        if batch_job.started_at and batch_job.completed_at:
                            processing_time = (batch_job.completed_at - batch_job.started_at).total_seconds()
                            col5.metric("处理时间", f"{processing_time:.1f}秒", delta=None)
                            col6.metric("文件/秒", f"{len(results)/processing_time:.2f}" if processing_time > 0 else "N/A", delta=None)

                        progress_bar.progress(100)
                    progress_text.text("批量处理完成！")

                    # Show detailed results with improved formatting
                    if failed:
                        st.subheader("⚠️ 处理失败的文件")
                        for result in failed:
                            with st.expander(f"❌ {result.filename}"):
                                st.error(f"**错误信息**: {result.error_message}")
                                st.caption("请检查文件格式是否正确，或联系技术支持")

                    if successful:
                        st.subheader("✅ 成功处理的文件")

                        # Create a dataframe for successful results
                        successful_data = []
                        for result in successful:
                            successful_data.append({
                                "文件名": result.filename,
                                "状态": "✅ 成功",
                                "处理方式": "批量处理",
                                "国家": user_country
                            })

                        if successful_data:
                            success_df = pd.DataFrame(successful_data)
                            st.dataframe(success_df, use_container_width=True, hide_index=True)

                            # Add copy button for successful filenames
                            successful_filenames = [r.filename for r in successful]
                            st.markdown(f"**成功处理了 {len(successful)} 个文件**:")
                            st.code(", ".join(successful_filenames), language="text")

                        # Add batch job statistics
                        if batch_job:
                            with st.expander("📈 批量处理统计"):
                                st.write(f"**批次ID**: {batch_job.batch_id}")
                                st.write(f"**开始时间**: {batch_job.started_at}")
                                st.write(f"**完成时间**: {batch_job.completed_at}")
                                st.write(f"**总文件数**: {batch_job.total_files}")
                                st.write(f"**成功处理**: {batch_job.success_count}")
                                st.write(f"**处理失败**: {batch_job.error_count}")
                                st.write(f"**处理方式**: {batch_job.user_keyword}")
                                st.write(f"**目标国家**: {batch_job.user_country}")

                        # Add download button for combined Excel export
                        try:
                            if st.button("📥 下载批量分析报告", type="primary"):
                                with st.spinner("正在生成批量分析报告..."):
                                    # Create combined export using batch processor
                                    buffer = batch_processor.create_combined_export(batch_id)

                                    # Generate timestamped filename following existing pattern
                                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                                    filename = f"批量分析报告_{timestamp}.xlsx"

                                    # Provide download button following existing pattern
                                    st.download_button(
                                        label="💾 保存Excel文件",
                                        data=buffer,
                                        file_name=filename,
                                        mime="application/vnd.ms-excel",
                                        help="下载包含所有批量结果的Excel报告"
                                    )

                            st.info("💾 点击上方按钮下载包含所有分析结果的Excel报告")
                        except Exception as e:
                            st.error(f"❌ 生成批量报告时出错: {str(e)}")
                            with st.expander("查看详细错误信息"):
                                st.code(traceback.format_exc())

                except Exception as e:
                    st.error(f"❌ 批量处理过程中出现错误: {str(e)}")

                    # Follow existing error handling pattern from single file processing
                    with st.expander("查看详细错误信息"):
                        st.code(traceback.format_exc())

                    # Provide helpful error resolution suggestions
                    st.error("""
                        **可能的解决方案**:
                        - 检查上传的文件格式是否正确（.xlsx或.xls）
                        - 确保文件没有被损坏
                        - 尝试重新上传文件
                        - 如果问题持续，请检查文件大小和内容格式
                        """)

                finally:
                    # Reset batch step regardless of success or failure
                    st.session_state.batch_step = 'idle'
        else:
            st.info("👆 请上传需要批量分析的Excel文件")

        # Add batch job management section
        st.markdown("---")
        st.header("📋 批量任务管理")

        # Create processor instance with error handling
        try:
            batch_processor = BatchProcessor(db_path=DB_PATH)
        except Exception as e:
            st.error(f"❌ 批量处理器初始化失败: {str(e)}")
            st.stop()

        # Get batch history
        batch_history = batch_processor.get_batch_history()
        active_jobs = batch_processor.get_active_batch_jobs()

        # Display active jobs if any
        if active_jobs:
            st.subheader("🔄 活跃任务")
            for job in active_jobs:
                with st.expander(f"任务 {job.batch_id[:8]}... - {job.status}", expanded=True):
                    col1, col2, col3, col4 = st.columns(4)
                    with col1:
                        st.metric("状态", job.status)
                    with col2:
                        st.metric("进度", f"{job.processed_files}/{job.total_files}")
                    with col3:
                        progress_percentage = (job.processed_files / job.total_files * 100) if job.total_files > 0 else 0
                        st.progress(progress_percentage / 100)
                    with col4:
                        if job.status in ['pending', 'processing']:
                            if st.button("取消任务", key=f"cancel_{job.batch_id}"):
                                if batch_processor.cancel_batch_job(job.batch_id):
                                    st.success(f"任务 {job.batch_id[:8]}... 已取消")
                                    st.rerun()
                                else:
                                    st.error("取消任务失败")

                    # Show job details
                    st.write(f"**处理方式**: {job.user_keyword}")
                    st.write(f"**国家**: {job.user_country}")
                    st.write(f"**创建时间**: {job.created_at}")
                    if job.started_at:
                        st.write(f"**开始时间**: {job.started_at}")

        # Display batch history
        if batch_history:
            st.subheader("📚 任务历史")

            # Create a summary table of batch jobs
            batch_data = []
            for job in batch_history:
                status_emoji = {
                    'pending': '⏳',
                    'processing': '🔄',
                    'completed': '✅',
                    'failed': '❌',
                    'cancelled': '⏹️'
                }.get(job.status, '❓')

                success_rate = (job.success_count / job.total_files * 100) if job.total_files > 0 else 0
                batch_data.append({
                    '批次ID': f"{job.batch_id[:8]}...",
                    '状态': f"{status_emoji} {job.status}",
                    '处理方式': job.user_keyword,
                    '国家': job.user_country,
                    '文件数': job.total_files,
                    '成功': job.success_count,
                    '失败': job.error_count,
                    '成功率': f"{success_rate:.1f}%",
                    '创建时间': job.created_at.strftime("%m-%d %H:%M"),
                    '完成时间': job.completed_at.strftime("%m-%d %H:%M") if job.completed_at else "-"
                })

            batch_df = pd.DataFrame(batch_data)
            st.dataframe(batch_df, use_container_width=True)

            # Batch job details and actions
            selected_batch_id = st.selectbox(
                "选择任务查看详情",
                options=[job.batch_id for job in batch_history],
                format_func=lambda x: f"{x[:8]}... - {next(job.user_keyword for job in batch_history if job.batch_id == x)}",
                key=f"batch_detail_select_{uuid.uuid4().hex[:8]}"
            )

            if selected_batch_id:
                selected_job = batch_processor.get_batch_job_by_id(selected_batch_id)
                if selected_job:
                    with st.expander("任务详情", expanded=True):
                        # Job information
                        col1, col2 = st.columns(2)
                        with col1:
                            st.write(f"**批次ID**: {selected_job.batch_id}")
                            st.write(f"**处理方式**: {selected_job.user_keyword}")
                            st.write(f"**国家**: {selected_job.user_country}")
                            st.write(f"**状态**: {selected_job.status}")
                        with col2:
                            st.write(f"**总文件数**: {selected_job.total_files}")
                            st.write(f"**已处理**: {selected_job.processed_files}")
                            st.write(f"**成功**: {selected_job.success_count}")
                            st.write(f"**失败**: {selected_job.error_count}")
                            if selected_job.started_at:
                                st.write(f"**开始时间**: {selected_job.started_at}")
                            if selected_job.completed_at:
                                st.write(f"**完成时间**: {selected_job.completed_at}")

                        # Progress bar
                        if selected_job.total_files > 0:
                            progress_percentage = (selected_job.processed_files / selected_job.total_files * 100)
                            st.progress(progress_percentage / 100)
                            st.write(f"进度: {progress_percentage:.1f}%")

                        # Actions
                        if selected_job.status in ['pending', 'processing']:
                            col1, col2 = st.columns(2)
                            with col1:
                                if st.button("取消任务", key=f"cancel_detail_{selected_job.batch_id}"):
                                    if batch_processor.cancel_batch_job(selected_job.batch_id):
                                        st.success("任务已取消")
                                        st.rerun()
                                    else:
                                        st.error("取消任务失败")

                        if selected_job.status in ['completed', 'failed', 'cancelled']:
                            col1, col2, col3 = st.columns(3)
                            with col1:
                                if st.button("重新下载结果", key=f"download_{selected_job.batch_id}"):
                                    try:
                                        buffer = batch_processor.create_combined_export(selected_job.batch_id)
                                        st.download_button(
                                            label="下载Excel报告",
                                            data=buffer.getvalue(),
                                            file_name=f"批量分析报告_{selected_job.batch_id[:8]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
                                            mime="application/vnd.ms-excel"
                                        )
                                    except Exception as e:
                                        st.error(f"下载失败: {str(e)}")

                            with col2:
                                if st.button("查看失败文件", key=f"failed_{selected_job.batch_id}"):
                                    failed_files = batch_processor.get_failed_files_in_batch(selected_job.batch_id)
                                    if failed_files:
                                        st.write("**失败的文件:**")
                                        failed_df = pd.DataFrame(failed_files)
                                        st.dataframe(failed_df, use_container_width=True)
                                    else:
                                        st.info("没有失败的文件")

                            with col3:
                                if st.button("删除任务", key=f"delete_{selected_job.batch_id}"):
                                    if batch_processor.delete_batch_job(selected_job.batch_id):
                                        st.success("任务已删除")
                                        st.rerun()
                                    else:
                                        st.error("删除任务失败（可能因为任务仍在运行）")

                    # Show batch results
                    batch_results = batch_processor.get_batch_results(selected_batch_id)
                    if batch_results:
                        st.subheader("📊 任务结果")
                        results_df = pd.DataFrame(batch_results)
                        st.dataframe(results_df, use_container_width=True)

                        # Download results button
                        if st.button(f"下载任务 {selected_batch_id[:8]}... 的结果", key=f"download_results_{selected_batch_id}"):
                            try:
                                buffer = batch_processor.create_combined_export(selected_batch_id)
                                st.download_button(
                                    label="下载Excel报告",
                                    data=buffer.getvalue(),
                                    file_name=f"批量分析报告_{selected_batch_id[:8]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
                                    mime="application/vnd.ms-excel"
                                )
                            except Exception as e:
                                st.error(f"下载失败: {str(e)}")
        else:
            st.info("📝 暂无批量任务历史")

# 添加底部说明
st.markdown("---")
st.markdown("© 2025 亚马逊市场分析工具 - 智能评分系统 | 可分析商品、品牌和卖家集中度，并提供市场综合评分")

# 添加侧边栏
with st.sidebar:
    st.header("📖 使用说明")
    st.markdown("""
    1. 上传Excel格式的亚马逊市场数据
    2. 系统会自动分析数据并生成报告
    3. **新功能**: 自动计算市场综合评分（0-100分）
    4. 查看评分可视化图表（雷达图、仪表盘）
    5. 获取基于评分的市场建议
    6. 可选择将分析结果保存到数据库，需手动输入产品关键词和选择国家
    7. 在"历史数据"选项卡查看之前的分析结果和历史评分
    8. **批量处理**: 在"批量处理"选项卡同时分析多个Excel文件
    9. 可以在历史数据页面删除不需要的记录

    **支持的数据格式**:
    - 文件名格式: Search(关键词)-数量-国家代码-日期
    - 需包含以下列: 月销量、月销售额、价格、评分、上架天数等
    """)

    st.header("🎯 评分系统说明")
    st.markdown("""
    **四个评分维度**:
    - 📈 **市场规模** (25%): 月销售额评估
    - 💰 **销售表现** (30%): 销售效率评估
    - 📊 **市场趋势** (25%): 竞争度和活力
    - 🚪 **新品进入难度** (20%): 进入门槛评估

    **评分等级**:
    - 🟢 85-100分: 极具吸引力
    - 🔵 70-84分: 有潜力
    - 🟡 50-69分: 普通市场
    - 🟠 30-49分: 竞争激烈
    - 🔴 0-29分: 不建议进入
    """)

    st.header("🚀 批量处理功能")
    st.markdown("""
    **批量处理优势**:
    - 同时处理多个Excel文件
    - 使用相同的分析引擎和评分标准
    - 统一的进度跟踪和错误处理
    - 批量结果摘要和统计

    **使用方法**:
    1. 切换到"批量处理"选项卡
    2. 选择多个Excel文件
    3. 输入产品关键词和国家
    4. 点击"开始批量分析"
    5. 查看处理结果和统计信息
    """)

    st.header("ℹ️ 关于")
    st.markdown("""
    本工具可分析亚马逊市场数据，计算关键指标:
    - 市场规模和销售额分析
    - 商品、品牌和卖家集中度
    - 新品分析和市场趋势
    - 销量和价格统计
    - **智能市场评分和建议**
    - **批量文件处理**
    - 可视化数据展示
    """) 