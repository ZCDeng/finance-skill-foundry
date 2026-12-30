FROM python:3.13-slim-bookworm AS jail
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    sed -i "s|http://deb.debian.org|https://deb.debian.org|g" /etc/apt/sources.list.d/debian.sources && \
    apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends bison flex g++ libprotobuf-dev libnl-route-3-dev make pkg-config protobuf-compiler
WORKDIR /src
COPY build/sandbox/*.tar.gz /tmp/
RUN tar xzf /tmp/jail.tar.gz --strip-components=1 && tar xzf /tmp/kafel.tar.gz --strip-components=1 -C kafel && make -j3

FROM python:3.13-slim-bookworm
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    sed -i "s|http://deb.debian.org|https://deb.debian.org|g" /etc/apt/sources.list.d/debian.sources && \
    apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends libprotobuf32 libnl-route-3-200 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir 'openpyxl>=3.1,<4' && useradd --create-home --uid 1000 worker
COPY --from=jail /src/nsjail /usr/local/bin/nsjail
WORKDIR /app
RUN install -d -o 1000 -g 1000 -m 0700 /run/foundry-script
COPY foundry/ foundry/
ENV PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
CMD ["python","-m","foundry.compute.script_worker"]
