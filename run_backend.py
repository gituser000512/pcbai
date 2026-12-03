"""
Entry point to run the DeepPCB Local Functional Replica server.
"""
import os
import sys
import uvicorn

if __name__ == "__main__":
    backend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    host = os.environ.get("PCBAI_HOST", "0.0.0.0")
    port = int(os.environ.get("PCBAI_PORT", "5174"))
    print("==========================================================")
    print("   PCBai — Native Engineering Hub                         ")
    print("==========================================================")
    print(f"Server starting at: http://127.0.0.1:{port} (bound to {host})")
    print(f"API Documentation:  http://127.0.0.1:{port}/docs")
    print("Press Ctrl+C to terminate.")
    print("==========================================================")
    uvicorn.run("backend.app.main:app", host=host, port=port, reload=True)
