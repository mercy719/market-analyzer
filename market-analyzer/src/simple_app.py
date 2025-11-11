import streamlit as st
import pandas as pd
import numpy as np
from datetime import datetime

# 设置页面配置
st.set_page_config(
    page_title="市场分析工具",
    page_icon="📊",
    layout="wide"
)

# 主标题
st.title("🏆 市场分析工具")

# 侧边栏
st.sidebar.header("分析配置")
product_name = st.sidebar.text_input("产品关键词", placeholder="例如: wireless earbuds")
country = st.sidebar.selectbox("目标国家", ["US", "DE", "UK", "JP", "FR", "CA", "AU"])

# 主界面
if st.sidebar.button("开始分析", type="primary"):
    if product_name and country:
        st.success(f"正在分析产品: {product_name} 在 {country} 的市场情况...")

        # 模拟市场数据
        categories = {
            "基础销售数据": {
                "月销售量": "15,234",
                "月销售额": "$245,678",
                "平均价格": "$16.12",
                "平均销量": "1,523"
            },
            "平均和中位数统计": {
                "平均评分数量": "2,345",
                "平均星级": "4.2/5.0",
                "中位数价格": "$14.99",
                "中位数评分数量": "1,876"
            },
            "配送方式占比": {
                "FBA占比": "78.5%",
                "FBM占比": "18.2%",
                "AMZ占比": "3.3%"
            },
            "集中度指标": {
                "商品集中度": "0.245",
                "品牌集中度": "0.567",
                "卖家集中度": "0.123"
            },
            "卖家地理分布": {
                "本地卖家占比": "34.2%",
                "中国卖家占比": "65.8%"
            }
        }

        # 添加复制市场数据按钮
        st.subheader("详细市场数据")

        if st.button("📋 复制市场数据", key="market_copy_button"):
            # 构建复制文本
            copy_text = f"产品关键词: {product_name}\n"
            copy_text += f"国家: {country}\n\n"

            for category, data in categories.items():
                copy_text += f"【{category}】\n"
                for field, value in data.items():
                    copy_text += f"{field}\t{value}\n"
                copy_text += "\n"

            # 显示可复制的文本
            st.code(copy_text, language="")
            st.success("✅ 数据已准备完成！请选中上方文本框内容进行复制。")

        # 显示表格数据，每行都有复制按钮
        for category, data in categories.items():
            st.write(f"**{category}**")

            # 创建带复制按钮的表格
            for field, value in data.items():
                col1, col2 = st.columns([3, 1])
                with col1:
                    st.write(f"**{field}**: {value}")
                with col2:
                    if st.button("📋", key=f"copy_{category}_{field}"):
                        # 复制单个数据项
                        single_copy_text = f"{field}\t{value}"
                        st.code(single_copy_text, language="")
                        st.success(f"已复制: {field}")

        # 简单的评分
        st.subheader("🎯 市场评分")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("竞争度", "中等", "🟡")
        with col2:
            st.metric("市场需求", "良好", "🟢")
        with col3:
            st.metric("综合评分", "72/100", "🟢")

    else:
        st.warning("请输入产品关键词和选择目标国家")

# 底部信息
st.markdown("---")
st.markdown("💡 **使用提示**: 点击复制按钮可以快速复制所有市场数据，便于在Excel或其他文档中使用。")