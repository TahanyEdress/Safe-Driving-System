FROM dtcooper/raspberrypi-os:bookworm

ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=en_US.UTF-8
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Copy requirements file first
COPY requirements.txt .

# Install system dependencies and create a virtual environment
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3-venv \
        python3-picamera2 \
        ffmpeg \
        v4l-utils \
        sox \
        libatlas-base-dev \
        libjpeg-dev \
        libtiff5-dev \
        libpng-dev \
        pkg-config \
        libgtk-3-dev \
        libglib2.0-0 \
        libsm6 \
        libxext6 \
        libxrender1 \
        locales \
        build-essential \
        libcap-dev && \
    python3 -m venv /opt/venv --system-site-packages && \
    /opt/venv/bin/pip install --upgrade pip setuptools wheel && \
    # Remove picamera2 from requirements because it’s installed via apt
    sed -i '/picamera2/d' requirements.txt && \
    # Install Python dependencies
    /opt/venv/bin/pip install --no-cache-dir -r requirements.txt && \
    # ✅ Install TensorFlow 2.13 
    /opt/venv/bin/pip install --no-cache-dir tensorflow==2.13.* && \
    rm -rf /var/lib/apt/lists/*

# Copy your script and Keras model into the container
COPY ex.py my_model.h5 ./ 
# Run using the virtual environment (venv)
CMD ["/opt/venv/bin/python3", "ex.py"]
