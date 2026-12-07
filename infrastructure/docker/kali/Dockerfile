FROM kasmweb/core-debian-bookworm:1.16.0
USER root

COPY setup.sh /tmp/build/setup.sh
COPY scripts/ /tmp/build/scripts/
RUN bash /tmp/build/setup.sh && rm -rf /tmp/build

USER 1000