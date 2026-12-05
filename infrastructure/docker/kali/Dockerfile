FROM kasmweb/core-debian-bookworm:1.16.0
USER root

COPY setup-kali.sh /tmp/build/setup-kali.sh
COPY scripts/ /tmp/build/scripts/
RUN bash /tmp/build/setup-kali.sh && rm -rf /tmp/build

USER 1000