"""yt2bk 실행 파일. yt2bk 폴더에서 `.venv\\Scripts\\python.exe main.py` 또는 run.bat으로 실행한다."""
import os
import sys

from PySide6 import QtWebEngineWidgets  # noqa: F401  EPUB 보기 창용. QApplication보다 먼저 불러야 한다
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.main_window import MainWindow  # noqa: E402
from core.library import Library  # noqa: E402


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("yt2bk")
    app.setFont(QFont("Malgun Gothic", 10))
    window = MainWindow(Library(os.path.join(HERE, "library")), os.path.join(HERE, "assets"))
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
