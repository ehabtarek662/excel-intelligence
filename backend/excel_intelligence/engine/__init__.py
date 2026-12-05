"""Excel Intelligence analysis engine (shared by the web and desktop apps).

Pure Python library: no web framework, no UI. Everything the dashboard, the AI
assistant and the Excel report show comes from the objects built here.
"""
from .pipeline import analyze_workbook, load_workbook_frames, WorkbookAnalysis  # noqa: F401
