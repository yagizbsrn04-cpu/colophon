import os

# ONNX Runtime reports its use to Microsoft unless this is set before it is loaded. Nothing here may report anything.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
