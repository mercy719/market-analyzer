#!/bin/bash

# 市场分析工具 Docker 部署脚本
# 作者: Market Analyzer Team
# 版本: 1.0

set -e  # 遇到错误立即退出

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 日志函数
log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 检查 Docker 是否安装
check_docker() {
    if ! command -v docker &> /dev/null; then
        log_error "Docker 未安装或不可用，请先安装 Docker"
        exit 1
    fi
    log_info "Docker 检查通过"
}

# 检查 docker-compose 是否安装
check_docker_compose() {
    if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
        log_warn "docker-compose 未安装，将使用纯 Docker 部署"
        COMPOSE_AVAILABLE=false
    else
        log_info "Docker Compose 检查通过"
        COMPOSE_AVAILABLE=true
    fi
}

# 创建必要的目录
create_directories() {
    log_info "创建必要的目录..."
    mkdir -p data uploads temp backups
    chmod 755 data uploads temp
    chmod 700 backups

    # 设置权限
    if [ -f "data/market_analysis.db" ]; then
        chown $(id -u):$(id -g) data/market_analysis.db
        chmod 664 data/market_analysis.db
    fi
}

# 构建镜像
build_image() {
    log_info "开始构建 Docker 镜像..."
    docker build -t market-analyzer:latest .
    log_info "Docker 镜像构建完成"
}

# 部署应用
deploy() {
    log_info "开始部署应用..."

    # 停止现有容器
    stop_containers

    if [ "$COMPOSE_AVAILABLE" = true ]; then
        # 使用 docker-compose
        docker-compose up -d
        log_info "应用部署完成 (使用 docker-compose)"
    else
        # 使用纯 Docker
        docker run -d \
            --name market-analyzer \
            -p 8501:8501 \
            -v "$(pwd)/data:/app/data" \
            -v "$(pwd)/uploads:/app/uploads" \
            -v "$(pwd)/temp:/app/temp" \
            --restart unless-stopped \
            market-analyzer:latest
        log_info "应用部署完成 (使用纯 Docker)"
    fi
}

# 停止现有容器
stop_containers() {
    log_info "停止现有容器..."

    if [ "$COMPOSE_AVAILABLE" = true ]; then
        docker-compose down --remove-orphans 2>/dev/null || true
    fi

    # 停止单独容器
    docker stop market-analyzer 2>/dev/null || true
    docker rm market-analyzer 2>/dev/null || true
    docker stop market-analyzer-nginx 2>/dev/null || true
    docker rm market-analyzer-nginx 2>/dev/null || true
    docker stop market-analyzer-redis 2>/dev/null || true
    docker rm market-analyzer-redis 2>/dev/null || true
}

# 启动服务
start_services() {
    log_info "启动服务..."

    if [ "$COMPOSE_AVAILABLE" = true ]; then
        # 检查是否需要启动特定服务
        if [ "$1" = "production" ]; then
            docker-compose --profile production up -d
        elif [ "$1" = "backup" ]; then
            docker-compose --profile backup up -d
        else
            docker-compose up -d
        fi
    fi

    log_info "服务启动完成"
}

# 查看日志
view_logs() {
    if [ "$COMPOSE_AVAILABLE" = true ]; then
        docker-compose logs -f
    else
        docker logs -f market-analyzer
    fi
}

# 健康检查
health_check() {
    log_info "执行健康检查..."

    # 检查容器状态
    if docker ps --format "table {{.Names}}\t{{.Status}}" | grep -q "market-analyzer"; then
        log_info "✓ 应用容器运行正常"

        # 检查端口
        if curl -s http://localhost:8501/_stcore/health > /dev/null 2>&1; then
            log_info "✓ 应用健康检查通过"
        else
            log_error "✗ 应用健康检查失败"
            return 1
        fi
    else
        log_error "✗ 应用容器未运行"
        return 1
    fi
}

# 备份数据
backup_data() {
    log_info "开始备份数据..."

    BACKUP_DIR="backups/$(date +%Y%m%d_%H%M%S)"
    mkdir -p "$BACKUP_DIR"

    # 备份数据库
    if [ -f "data/market_analysis.db" ]; then
        cp data/market_analysis.db "$BACKUP_DIR/"
        log_info "数据库已备份到: $BACKUP_DIR/market_analysis.db"
    fi

    # 备份配置文件
    if [ -f "nginx/nginx.conf" ]; then
        cp -r nginx "$BACKUP_DIR/"
        log_info "Nginx 配置已备份到: $BACKUP_DIR/nginx/"
    fi

    log_info "数据备份完成"
}

# 清理旧镜像
cleanup_images() {
    log_info "清理旧的 Docker 镜像..."
    docker image prune -f
    docker volume prune -f
    log_info "清理完成"
}

# 显示帮助信息
show_help() {
    echo "市场分析工具 Docker 部署脚本"
    echo ""
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  build              - 构建镜像"
    echo "  deploy             - 部署应用"
    echo "  deploy production  - 部署生产环境 (包含 Nginx)"
    echo "  deploy backup      - 部署备份服务"
    echo "  start              - 启动服务"
    echo "  stop               - 停止服务"
    echo "  restart            - 重启服务"
    echo "  logs               - 查看日志"
    echo "  status             - 查看状态"
    echo "  health             - 健康检查"
    echo "  backup             - 备份数据"
    echo "  cleanup            - 清理旧镜像"
    echo "  all                - 完整部署 (构建 + 部署)"
    echo "  help               - 显示帮助信息"
    echo ""
    echo "示例:"
    echo "  $0 all           # 完整部署"
    echo "  $0 deploy         # 部署应用"
    echo "  $0 logs           # 查看日志"
    echo "  $0 health         # 健康检查"
}

# 主函数
main() {
    log_info "市场分析工具 Docker 部署脚本 v1.0"

    # 检查环境
    check_docker
    check_docker_compose

    # 创建目录
    create_directories

    # 处理命令行参数
    case "${1:-help}" in
        "build")
            build_image
            ;;
        "deploy")
            build_image
            deploy
            ;;
        "start")
            start_services "${2:-}"
            ;;
        "stop")
            stop_containers
            ;;
        "restart")
            stop_containers
            sleep 2
            deploy
            ;;
        "logs")
            view_logs
            ;;
        "status")
            docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
            ;;
        "health")
            health_check
            ;;
        "backup")
            backup_data
            ;;
        "cleanup")
            cleanup_images
            ;;
        "all")
            build_image
            deploy
            health_check
            ;;
        "help"|"-h"|"--help")
            show_help
            ;;
        *)
            log_error "未知选项: $1"
            show_help
            exit 1
            ;;
    esac

    log_info "脚本执行完成!"
}

# 执行主函数
main "$@"