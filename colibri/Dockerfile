FROM python:3.12-bookworm AS build
WORKDIR /src
RUN git init && git remote add origin https://github.com/JustVugg/colibri.git && \
    git fetch --depth 1 origin 3f367b9bd0b426db1856948c0df94219e1b1a0b7 && git checkout --detach FETCH_HEAD
# Docker Desktop on Apple Silicon can misdetect dot-product support with -mcpu=native.
RUN if [ "$(uname -m)" = aarch64 ]; then export ARCH=armv8.2-a+dotprod+fp16; fi && \
    make -C c -j 3 qwen36 && cp "$(gcc -print-file-name=libgomp.so.1)" /libgomp.so.1

FROM python:3.12-slim-bookworm
COPY --from=build /libgomp.so.1 /usr/local/lib/
RUN ldconfig && useradd -m -u 10001 runner
COPY --from=build /src/c /app/c
WORKDIR /app/c
USER runner
ENV PYTHONUNBUFFERED=1 OMP_NUM_THREADS=4
ENTRYPOINT ["python3", "coli"]
