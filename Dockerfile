FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY THIRD_PARTY_NOTICES.md /build/THIRD_PARTY_NOTICES.md
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS base

# Record the exact Debian packages on offer. Release builds pass a new value each time, so the
# layer that installs them is reused only while Debian has no newer versions.
# Kernel headers change with every kernel update, but nothing in the image runs them. They are
# left out here and updated together with the next other package.
FROM base AS system-packages
ARG PACKAGE_CHECK=
RUN echo "Package check: ${PACKAGE_CHECK:-local}" \
    && mkdir /system-packages \
    && echo git build-essential libffi-dev libssl-dev tzdata ca-certificates unzip ccache=4.8+really4.7.5-1 > /system-packages/names \
    && apt-get update \
    && apt-get install --print-uris -qq --no-install-recommends $(cat /system-packages/names) > /tmp/uris \
    && grep -v '/linux-libc-dev_' /tmp/uris | sort > /system-packages/versions \
    && test -s /system-packages/versions

# Two small networks read the numbers on gauges. Only they and their licenses are taken.
FROM base AS label-networks
ADD --checksum=sha256:2ee479ab844a802aaffb22b8dd3ae05b5a5f73094578cfdd533c16bf8431a31d https://files.pythonhosted.org/packages/95/6b/9867b4316ef83931a631470c9a79145a4f1206866085363b012b7bf58c75/rapidocr-3.10.1-py3-none-any.whl /tmp/rapidocr.whl
RUN python -m zipfile -e /tmp/rapidocr.whl /tmp/rapidocr \
    && mkdir /models \
    && cp /tmp/rapidocr/rapidocr/models/PP-OCRv6_det_small.onnx \
        /tmp/rapidocr/rapidocr/models/PP-OCRv6_rec_small.onnx \
        /tmp/rapidocr/rapidocr-3.10.1.dist-info/licenses/* /models/ \
    && find /models -exec touch -d @0 {} +

# Layers run from rarely to often changed, so an app update downloads only the last few.
FROM base AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 METER_DATA_DIR=/data/workbench
WORKDIR /app
# Corresponding multimedia source and wheel recipes, available alongside the installed libraries.
ADD --chmod=644 --checksum=sha256:84960df915059e8754fef2cd7c9afeb614062b1b5458ec471eecee619ee04e98 https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.gz /usr/share/ai-on-the-ha/sources/ffmpeg-9.0.2.tar.gz
ADD --chmod=644 --checksum=sha256:2130e8c2fb3b79d1086186f78e59e8bc8d1a6aedf17ab3907f4cb9ae20918c41 https://codeload.github.com/openssl/openssl/tar.gz/refs/tags/OpenSSL_1_1_1w /usr/share/ai-on-the-ha/sources/openssl-1.1.1w.tar.gz
ADD --chmod=644 --checksum=sha256:1471ea20c7d1eea47207f4322a66cd47167309eb9921ed1957b70fd638212e73 https://codeload.github.com/opencv/opencv-python/tar.gz/329633e9cd653b68e412c800966bd2d79cd1991e /usr/share/ai-on-the-ha/sources/opencv-python-build-95.tar.gz
ADD --chmod=644 --checksum=sha256:e1bb1f919fe04ced4da497c1f9f4e2e3174c74c0080d889cc368d8fddb495870 https://snapshot.debian.org/file/3a944cb6b77e1491b65dd0885ab3082eb4246f59 /usr/share/ai-on-the-ha/sources/unzip_6.0-28+deb12u1.dsc
ADD --chmod=644 --checksum=sha256:036d96991646d0449ed0aa952e4fbe21b476ce994abc276e49d30e686708bd37 https://snapshot.debian.org/file/abf7de8a4018a983590ed6f5cbd990d4740f8a22 /usr/share/ai-on-the-ha/sources/unzip_6.0.orig.tar.gz
ADD --chmod=644 --checksum=sha256:defefe4900f2065b9f067652645fe7e5d99421566565d8b743cc7c5636deb4fe https://snapshot.debian.org/file/ed99a409bcc7310b9e30f3fa684acdde10243550 /usr/share/ai-on-the-ha/sources/unzip_6.0-28+deb12u1.debian.tar.xz
ADD --chmod=644 --checksum=sha256:910ae411c9462f07667e46540af3dbb30f46413ddd90f1f176781666042dbb38 https://snapshot.debian.org/file/332e06d4154686123a5002c8f37079f376ce3144 /usr/share/ai-on-the-ha/sources/libxcrypt_4.4.33-2.dsc
ADD --chmod=644 --checksum=sha256:23194c9b0642533fb27fe8c33391d3fa838a55e17e5a88a419ed31548b0721c9 https://snapshot.debian.org/file/515d4096188f5aca43d79a6ddc17e029d9c3129a /usr/share/ai-on-the-ha/sources/libxcrypt_4.4.33-2.debian.tar.xz
ADD --chmod=644 --checksum=sha256:5e2da5cb5f263e9ac4c4b3f49c75e3b8523889210f45c60bb7e97b229c75a10b https://snapshot.debian.org/file/7c9fdb44d0fc0bb8c316bfbc3328394ac41ba79e /usr/share/ai-on-the-ha/sources/libxcrypt_4.4.33.orig.tar.xz
ADD --chmod=644 --checksum=sha256:d41a74060db4ab7cb79fe4a3f64c6b6aa035b74eb396a0d60cb7d35ea7b14c89 https://deb.debian.org/debian/pool/main/c/ccache/ccache_4.8+really4.7.5-1.dsc /usr/share/ai-on-the-ha/sources/ccache_4.8+really4.7.5-1.dsc
ADD --chmod=644 --checksum=sha256:732934ab70c197958926e6df99a42c83458b05cbac167cf1a139539a0e4f1a8c https://deb.debian.org/debian/pool/main/c/ccache/ccache_4.8+really4.7.5.orig.tar.xz /usr/share/ai-on-the-ha/sources/ccache_4.8+really4.7.5.orig.tar.xz
ADD --chmod=644 --checksum=sha256:eeab7021f9f22c8998023035dffcdf5e38e96d601c4676fe11492cb69e508236 https://deb.debian.org/debian/pool/main/c/ccache/ccache_4.8+really4.7.5-1.debian.tar.xz /usr/share/ai-on-the-ha/sources/ccache_4.8+really4.7.5-1.debian.tar.xz
COPY --from=system-packages /system-packages/ /usr/share/ai-on-the-ha/system-packages/
RUN apt-get update \
    && apt-get install -y --no-install-recommends $(cat /usr/share/ai-on-the-ha/system-packages/names) \
    && rm -rf /var/lib/apt/lists/*
# Isolate ESPHome's Python dependencies from the web application.
# A new value installs current versions of the packages ESPHome depends on.
ARG COMPILER_REFRESH=
RUN echo "Compiler packages: ${COMPILER_REFRESH:-current}" \
    && python -m venv /opt/compiler \
    && /opt/compiler/bin/pip install --no-cache-dir esphome==2026.11.3 \
    && ln -s /opt/compiler/bin/esphome /usr/local/bin/esphome
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --link --from=label-networks /models/ /usr/share/ai-on-the-ha/models/
COPY firmware/ ./firmware/
COPY --chmod=755 firmware/sdk-ccache /opt/firmware-tools/bin/ccache
ENV PATH="/opt/firmware-tools/bin:${PATH}"
COPY backend/ ./backend/
COPY scripts/server.py ./scripts/server.py
COPY VERSION LICENSE THIRD_PARTY_NOTICES.md ./
COPY --from=frontend /build/frontend/dist ./frontend/dist
EXPOSE 8099
CMD ["python", "scripts/server.py", "--host", "0.0.0.0"]

# Private deployments can move the SDK compilation to their image builder.
FROM runtime AS firmware-seed-builder
COPY scripts/check_firmware.py scripts/check_firmware.py
RUN python scripts/check_firmware.py --prepare-seed /opt/firmware-seed

FROM runtime AS with-firmware-seed
COPY --from=firmware-seed-builder /opt/firmware-seed /opt/firmware-seed

FROM runtime AS default
