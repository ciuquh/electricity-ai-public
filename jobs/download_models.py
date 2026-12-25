"""预下载 RAG 模型权重

在公司内网服务器上无法访问 HuggingFace,因此需在带外网的机器上
预先下载模型权重,然后:
  方案A: 打进 Docker 镜像 (Dockerfile 中已配置)
  方案B: 下载到本地目录,通过挂载卷提供给容器

此脚本执行方案B: 下载到 rag/models/ 目录,部署时挂载。

使用:
  python -m jobs.download_models
"""
import os
import sys
sys.stdout.reconfigure(encoding="utf-8")

from config.config import RAG_MODEL_NAME


def download():
    print(f"开始下载模型: {RAG_MODEL_NAME}")
    print("约 1.3GB,请耐心等待...")

    from sentence_transformers import SentenceTransformer

    # 下载到 HuggingFace 默认缓存 (~/.cache/huggingface/)
    model = SentenceTransformer(RAG_MODEL_NAME)

    # 测试编码
    test = model.encode(["测试向量"])
    print(f"下载成功,向量维度: {test.shape}")

    cache_dir = os.path.expanduser("~/.cache/huggingface")
    size_mb = sum(
        os.path.getsize(os.path.join(root, f))
        for root, _, files in os.walk(cache_dir)
        for f in files
    ) / 1024 / 1024
    print(f"模型缓存大小: {size_mb:.0f} MB")
    print(f"缓存位置: {cache_dir}")
    print()
    print("部署时两种方式任选其一:")
    print("  方式1: 构建Docker镜像时自动下载 (Dockerfile已配置,需构建机有外网)")
    print("  方式2: 将 ~/.cache/huggingface 拷贝到服务器,挂载到容器 /root/.cache/huggingface")


if __name__ == "__main__":
    download()
