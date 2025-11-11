# 🏆 市场分析工具 (Market Analyzer)

一个基于 Streamlit 的智能市场分析平台，专为电商产品市场机会评估和竞争分析而设计。

## ✨ 主要功能

### 📊 智能市场评分
- **五维度评分体系**：竞争度、市场需求、盈利潜力、增长趋势、风险控制
- **AI驱动分析**：集成 Claude API 进行深度市场洞察
- **量化评分算法**：0-100分制，客观评估产品市场机会

### 📈 批量数据处理
- **高效批量处理**：支持单次处理 50+ 数据文件
- **自动化流程**：文件上传、分析、导出一站式完成
- **数据恢复机制**：异常断点自动恢复，确保数据安全

### 📋 可视化分析报告
- **交互式图表**：多维度数据可视化展示
- **详细分析报告**：PDF/Excel 格式导出
- **一键复制功能**：便捷的数据分享和协作

### 🗃️ 历史数据管理
- **数据持久化**：SQLite 数据库存储所有分析记录
- **搜索筛选**：按产品、国家、时间范围快速查找
- **对比分析**：历史数据对比，追踪市场变化

## 🚀 快速开始

### 环境要求
- Python 3.8+
- Docker (可选，推荐用于生产部署)

### 本地开发部署

1. **克隆项目**
   ```bash
   git clone <repository-url>
   cd market-analyzer
   ```

2. **创建虚拟环境**
   ```bash
   python -m venv venv
   source venv/bin/activate  # Linux/Mac
   # 或 venv\Scripts\activate  # Windows
   ```

3. **安装依赖**
   ```bash
   pip install -r requirements.txt
   ```

4. **配置环境变量**
   ```bash
   # 复制并编辑环境配置文件
   cp .env.example .env
   # 在 .env 中添加您的 Claude API 密钥
   ANTHROPIC_API_KEY=your_api_key_here
   ```

5. **启动应用**
   ```bash
   streamlit run src/app.py
   ```

   访问 http://localhost:8501

### Docker 部署 (推荐)

#### 快速部署
```bash
# 一键完整部署
./scripts/deploy.sh all
```

#### 手动部署
```bash
# 1. 构建镜像
./scripts/deploy.sh build

# 2. 部署应用
./scripts/deploy.sh deploy

# 3. 健康检查
./scripts/deploy.sh health
```

#### 生产环境部署
```bash
# 部署生产环境（包含 Nginx 反向代理）
./scripts/deploy.sh deploy production
```

## 📁 项目结构

```
market-analyzer/
├── src/                  # 源代码目录
│   ├── app.py           # 主应用程序
│   ├── simple_app.py    # 简化版应用
│   └── batch_processor.py # 批量处理模块
├── scripts/              # 脚本目录
│   └── deploy.sh        # 部署脚本
├── samples/              # 示例数据文件
├── config/               # 配置文件目录
├── docs/                 # 文档目录
├── requirements.txt      # Python 依赖
├── Dockerfile           # Docker 镜像配置
├── docker-compose.yml   # Docker Compose 配置
├── nginx/
│   └── nginx.conf       # Nginx 配置
├── data/                # 数据目录
├── analysis_results/    # 分析结果
├── logs/                # 日志文件
├── uploads/             # 上传文件
├── temp/                # 临时文件
└── backups/             # 备份文件
```

## 🎯 使用指南

### 1. 数据准备
- 支持 Excel (.xlsx, .xls) 和 CSV 格式
- 数据应包含产品名称、价格、销量、评价等关键信息
- 建议单文件不超过 10MB

### 2. 单产品分析
1. 进入"单个产品分析"页面
2. 输入产品关键词和目标国家
3. 点击"开始分析"
4. 查看详细评分和分析报告

### 3. 批量处理
1. 进入"批量处理"页面
2. 上传多个数据文件（支持拖拽）
3. 设置分析参数
4. 开始批量处理
5. 下载综合分析报告

### 4. 历史数据查看
1. 进入"历史数据"页面
2. 使用筛选器查找特定分析记录
3. 查看详细分析结果
4. 导出或对比历史数据

## ⚙️ 配置说明

### 环境变量 (.env)
```bash
# Claude API 配置
ANTHROPIC_API_KEY=your_claude_api_key

# 数据库配置
DATABASE_PATH=./data/market_analyzer.db

# 文件上传限制
MAX_FILE_SIZE=50MB
MAX_FILES_COUNT=100

# 日志配置
LOG_LEVEL=INFO
LOG_FILE=./logs/app.log
```

### Docker 配置
- **端口映射**：8501 (应用)
- **数据卷**：自动映射数据和配置目录
- **健康检查**：30秒间隔自动监控

## 🔧 Docker 管理命令

```bash
# 查看容器状态
./deploy.sh status

# 查看应用日志
./deploy.sh logs

# 重启服务
./deploy.sh restart

# 停止服务
./deploy.sh stop

# 启动服务
./deploy.sh start

# 健康检查
./deploy.sh health

# 备份数据
./deploy.sh backup

# 清理旧镜像
./deploy.sh cleanup
```

## 📊 API 集成

### Claude API 配置
1. 获取 API 密钥：https://console.anthropic.com/
2. 在 `.env` 文件中配置密钥
3. 重启应用使配置生效

### 支持的 API 功能
- 市场趋势分析
- 竞争对手评估
- 需求预测
- 风险评估

## 🔒 安全特性

- **数据加密**：敏感数据本地加密存储
- **访问控制**：基于文件权限的访问控制
- **安全日志**：完整的操作审计日志
- **备份恢复**：自动化数据备份和恢复

## 🐛 故障排除

### 常见问题

**Q: 应用启动失败**
```bash
# 检查依赖安装
pip install -r requirements.txt

# 检查端口占用
lsof -i :8501
```

**Q: Docker 容器无法启动**
```bash
# 检查 Docker 状态
docker --version
docker-compose --version

# 重新构建镜像
./deploy.sh build
```

**Q: API 调用失败**
- 检查 Claude API 密钥是否正确
- 确认网络连接正常
- 查看 API 配额是否充足

### 日志查看
```bash
# 应用日志
./deploy.sh logs

# 批量处理日志
tail -f logs/batch_processor_errors.log

# Streamlit 日志
streamlit logs
```

## 🤝 贡献指南

1. Fork 项目
2. 创建功能分支 (`git checkout -b feature/AmazingFeature`)
3. 提交更改 (`git commit -m 'Add some AmazingFeature'`)
4. 推送到分支 (`git push origin feature/AmazingFeature`)
5. 开启 Pull Request

## 📄 许可证

本项目采用 MIT 许可证 - 查看 [LICENSE](LICENSE) 文件了解详情

## 📞 支持

- 📧 邮箱：support@market-analyzer.com
- 🐛 问题反馈：[GitHub Issues](https://github.com/your-repo/issues)
- 📖 文档：[项目文档](https://docs.market-analyzer.com)

## 🎉 致谢

感谢以下开源项目：
- [Streamlit](https://streamlit.io/) - 快速构建数据应用的框架
- [Pandas](https://pandas.pydata.org/) - 数据处理库
- [Plotly](https://plotly.com/) - 交互式图表库
- [Anthropic Claude](https://www.anthropic.com/) - AI 分析能力

---

**🚀 开始您的市场分析之旅！**