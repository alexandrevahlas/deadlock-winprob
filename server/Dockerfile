# syntax=docker/dockerfile:1
# The deadlock-live-events server with live-events.patch, built from a pinned commit.
FROM rust:1.100-slim-trixie AS builder
ARG COMMIT=ac4ed357cb99c5efacb77c0f114c5cfe7bd8a1bf
RUN apt-get update \
    && apt-get install -y --no-install-recommends protobuf-compiler libprotobuf-dev ca-certificates gcc libssl-dev pkg-config cmake build-essential curl git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN curl -fsSL https://github.com/deadlock-api/deadlock-api/archive/$COMMIT.tar.gz | tar -xz --strip-components=1 --exclude='*/.cargo' --exclude='*/rust-toolchain.toml'
COPY live-events.patch /tmp/
RUN git apply /tmp/live-events.patch
RUN cargo build --release --locked --package deadlock-live-events --bin deadlock-live-events

FROM debian:trixie-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /app/target/release/deadlock-live-events /usr/local/bin/
COPY --from=builder /app/LICENSE /usr/local/share/doc/deadlock-live-events/
ENTRYPOINT ["/usr/local/bin/deadlock-live-events"]
