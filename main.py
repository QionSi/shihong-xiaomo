"""诗童小墨桌面版启动入口。

用法::

    python main.py

可选参数：

* ``--data-dir <目录>`` 指定配置、数据库与日志的存放目录（默认为
  ``~/.shihong_xiaomo``），方便做便携版或演示环境。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import List, Optional

# 保证从任意工作目录启动都能 import app 包
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.api_client import ApiClient  # noqa: E402
from app.config import ConfigManager  # noqa: E402
from app.db import Database  # noqa: E402
from app.judge import JudgeEngine  # noqa: E402
from app.scheduler import QuestionScheduler  # noqa: E402
from app.seed import ensure_seeded  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402
from app.ui.widgets import GLOBAL_QSS  # noqa: E402

APP_NAME = "诗童小墨"

LOGGER = logging.getLogger(__name__)

#: PyInstaller 打包后为 True（此时没有控制台，日志要落到文件）。
FROZEN = bool(getattr(sys, "frozen", False))


def setup_logging(log_path: Optional[Path] = None) -> None:
    """日志只记录事件，不打印任何密钥。

    打包成窗口程序后 stderr 不存在，所以额外写一份到数据目录的 ``app.log``。
    """

    handlers: List[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except OSError:
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers or [logging.NullHandler()],
    )


def show_fatal_error() -> None:
    """启动失败时尽量弹一个中文提示，而不是静默退出。"""

    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(
            None,
            APP_NAME,
            "启动时出错了。\n详细信息已写入数据目录下的 app.log，"
            "可以把那个文件发给开发者。",
        )
        del app
    except Exception:  # noqa: BLE001 - 弹窗失败就算了，别覆盖原始错误
        pass


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="诗童小墨 · 陪小学生玩古诗")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="配置/数据库存放目录，默认 ~/.shihong_xiaomo",
    )
    return parser.parse_args(argv)


def build_application() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("ShiTongXiaoMo")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(GLOBAL_QSS)
    return app


def main(argv: Optional[List[str]] = None) -> int:
    try:
        return _run(argv)
    except Exception:  # noqa: BLE001 - 打包后没有控制台，必须自己兜住
        logging.exception("启动失败")
        show_fatal_error()
        return 1


def _run(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    manager = ConfigManager(args.data_dir)
    setup_logging(manager.base_dir / "app.log")
    LOGGER.info("诗童小墨启动（打包运行=%s）", FROZEN)

    app = build_application()

    cfg = manager.load()
    LOGGER.info("数据目录：%s", manager.base_dir)

    db = Database(manager.db_path)
    db.init_schema()
    report = ensure_seeded(db)
    LOGGER.info(report.summary)

    api_client = ApiClient(cfg, db)

    # 启动流程：配置不完整时先弹设置对话框，允许"跳过，进入离线模式"。
    if not manager.is_api_ready(cfg):
        LOGGER.info("API 配置不完整，进入设置向导（可跳过）")
        dialog = SettingsDialog(cfg, manager, api_client, first_run=True)
        dialog.exec()
        cfg = manager.load()
        api_client.update_config(cfg)

    judge = JudgeEngine(db)
    scheduler = QuestionScheduler(db, judge)
    window = MainWindow(manager, cfg, db, api_client, judge, scheduler)
    window.show()

    try:
        return app.exec()
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
