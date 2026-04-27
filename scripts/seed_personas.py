"""初始化 / 重置 personas.yaml"""
from pathlib import Path

DEFAULT = Path(__file__).parent.parent / "config" / "personas.yaml"


def main():
    if DEFAULT.exists():
        print(f"已存在: {DEFAULT}")
        return
    print(f"已经在 git 中带了 {DEFAULT}，不需要重新生成")


if __name__ == "__main__":
    main()
