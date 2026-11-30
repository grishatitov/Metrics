import json
import platform
import socket


if __name__ == "__main__":
    print(json.dumps({"message": "Python container is running", "pod": socket.gethostname(),
                      "python": platform.python_version()}), flush=True)
