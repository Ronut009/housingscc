import os
import sys

# Add backend directory and parent directory to sys.path so imports work under Vercel Serverless runtime and locally
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

try:
    from backend.server import app
except ImportError:
    from server import app

# Expose app object for Vercel WSGI handler
__all__ = ['app']

