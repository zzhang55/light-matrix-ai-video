"""Test package bootstrap.

Importing any test as ``tests.<module>`` establishes the database safety
boundary before that module can import application code.
"""

from . import _server_test_runtime as _server_test_runtime
