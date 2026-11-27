"""
Entry point to run the DeepPCB Local Functional Replica server.
"""
import sys
import uvicorn

if __name__ == "__main__":
    print("==========================================================")
    print("   DeepPCB Local Functional Replica MVP - Engineering Hub ")
    print("==========================================================")
    print("Server starting at: http://127.0.0.1:8000")
    print("API Documentation:  http://127.0.0.1:8000/docs")
    print("Press Ctrl+C to terminate.")
    print("==========================================================")
    uvicorn.run("backend.app.main:app", host="127.0.0.1", port=8000, reload=True)
