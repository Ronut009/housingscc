import os
import sys

# Add backend directory to path so imports work under Vercel Serverless runtime
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))

from server import app

# Expose app object for Vercel WSGI handler
__all__ = ['app']
