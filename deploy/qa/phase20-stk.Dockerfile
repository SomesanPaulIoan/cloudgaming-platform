FROM private-cloud-gaming/qemu-builder:local
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
    libegl1 libgl1 libglx0 libx11-6 libxrandr2 libsdl2-2.0-0 libopenal1 libcurl4t64 \
    libfontconfig1 libvorbisfile3 libglu1-mesa libdbus-1-3 python3 xauth x11-utils && \
    apt-get clean
