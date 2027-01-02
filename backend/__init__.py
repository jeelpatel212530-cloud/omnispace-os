# OmniSpace Unified Full-Stack Web App Backend
import os

MOST_PIXELS = 80_000_000  # of a picture from outside
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(MOST_PIXELS))  # OpenCV reads it while it is loaded, and any part of the app may be the first to load it
