import sys
sys.stdout.reconfigure(encoding="utf-8")

# 重新训练模型的入口脚本
# Linux cron: 0 3 * * * cd /app && python -m jobs.retrain_model

from ml.train import train

if __name__ == "__main__":
    train()
