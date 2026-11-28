ARG BASE_IMAGE=public.ecr.aws/docker/library/ubuntu:24.04
FROM ${BASE_IMAGE} AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libsqlite3-dev libssl-dev libcurl4-openssl-dev libjson-c-dev python3 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY Makefile client.sh ./
COPY src ./src
COPY tests ./tests
COPY data ./data
RUN make test

FROM ${BASE_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libsqlite3-0 libssl3t64 libcurl4t64 libjson-c5 python3 \
    poppler-utils antiword python3-langdetect python3-docx \
    tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-jpn \
    tesseract-ocr-kor tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa \
    tesseract-ocr-rus tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 lingo \
    && install -d -m 0700 -o lingo -g lingo /app/.state
WORKDIR /app
COPY --from=build /app/build/lingoserver /usr/local/bin/lingoserver
COPY run-platform client.sh docker-start.sh setup_admin.py setup_deepseek.py web_gateway.py documents.py ./
COPY web ./web
COPY data/dictionary.tsv data/open-lexicon.tsv ./data/
ENV LINGO_SERVER_BINARY=/usr/local/bin/lingoserver \
    LINGO_WEB_BIND=0.0.0.0 \
    PYTHONDONTWRITEBYTECODE=1
USER lingo
EXPOSE 8765
CMD ["bash", "docker-start.sh"]
