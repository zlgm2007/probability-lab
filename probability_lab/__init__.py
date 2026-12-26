"""概率实验室：覆盖福彩双色球与体彩大乐透的本地数据与概率分析工具。

包内模块：
    paths   项目路径统一入口（数据、配置、报告、前端静态资源）
    server  Web 服务（纯标准库 ThreadingHTTPServer）
    ssq     双色球业务模块（爬虫、存储、模型、回测、留档）
    dlt     大乐透业务模块（与 ssq 同构，独立数据库）
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"