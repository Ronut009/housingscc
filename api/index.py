import os
import sys

# Add backend directory to sys.path for Vercel Serverless runtime
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))

from server import app  # type: ignore # pyright: ignore

# Top-level assignment for Vercel builder AST entrypoint scanner
app = app


