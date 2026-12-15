"""Builds the AK Book Works.app bundle (run by install.sh – you don't need to run this yourself)."""
from pathlib import Path

from setuptools import setup

HERE = Path(__file__).resolve().parent
VERSION = (HERE / "VERSION").read_text(encoding="utf-8").strip()

setup(
    name="AK Book Works",
    app=["desktop.py"],
    options={"py2app": {
        "alias": True,  # the app runs the code in this folder, so upgrades are just new files here
        "iconfile": str(HERE.parent / "branding" / "AppIcon.icns"),
        "plist": {
            "CFBundleName": "AK Book Works",
            "CFBundleDisplayName": "AK Book Works",
            "CFBundleIdentifier": "com.akbookworks.app",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "15.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.productivity",
            "LSEnvironment": {"PYTHONUTF8": "1", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"},
            "NSDocumentsFolderUsageDescription": "AK Book Works saves your Markdown files and watches your auto folder here.",
            "NSDesktopFolderUsageDescription": "AK Book Works can open books you keep on your Desktop.",
            "NSDownloadsFolderUsageDescription": "AK Book Works can open books from your Downloads folder.",
        },
    }},
)
