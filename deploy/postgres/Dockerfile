# PostgreSQL for the shared host: the exact image it already runs, plus the pgvector extension.
#
# The base is pinned to the digest of the running image (PostgreSQL 16.16, Alpine 3.24), so the
# PostgreSQL binary and the C library that defines text sort order are unchanged and the existing
# data directory, which also holds the Java project's database, is used as is. Only the pgvector
# files are added. (The public pgvector images are Debian-based; their different sort order could
# silently break text indexes built here, which is why they are not used.)
FROM postgres:16-alpine@sha256:f377d590e5474681d4d7838635031a2b50647923b7abfa803ce9b5ff35d5c663

ARG PGVECTOR_VERSION=0.8.7
ARG PGVECTOR_COMMIT=f37c13f68b57d2c3472b2214fbcff699d6d34876

# OPTFLAGS="" builds portable code (no -march=native); with_llvm=no skips JIT bitcode, which would
# need clang. The build tools are removed again in the same layer.
RUN apk add --no-cache --virtual .pgvector-build build-base git \
 && git clone --quiet --branch "v${PGVECTOR_VERSION}" --depth 1 https://github.com/pgvector/pgvector.git /tmp/pgvector \
 && test "$(git -C /tmp/pgvector rev-parse HEAD)" = "${PGVECTOR_COMMIT}" \
 && make -C /tmp/pgvector OPTFLAGS="" with_llvm=no \
 && make -C /tmp/pgvector install with_llvm=no \
 && rm -rf /tmp/pgvector \
 && apk del --no-network .pgvector-build

LABEL org.opencontainers.image.description="PostgreSQL 16 (postgres:16-alpine, pinned) with pgvector ${PGVECTOR_VERSION}"
