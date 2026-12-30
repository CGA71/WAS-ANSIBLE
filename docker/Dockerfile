# syntax=docker/dockerfile:1
# The work image: everything needed to run and check this repository. One
# image for three uses: a workstation (docker/compose.yml), the GitLab jobs
# (AIX_JOB_IMAGE, CI_BASE_IMAGE), an AWX Execution Environment.
#
#   bash docker/build.sh            build it and test it
#
# Built on a machine WITH internet access (Debian packages, ansible-runner,
# kubernetes); the Ansible toolchain, its collections and Node come from
# ci/offline, checked against SHA256SUMS. At run time nothing is downloaded.
#
# No inventory, key, password nor IBM binary goes in: the repository is
# mounted, the credentials are given at launch.

# ci/offline's wheels are for CPython 3.11 on Linux x86_64: change both.
ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        bash ca-certificates curl git jq less openssh-client openssl procps \
        sshpass unzip \
 && rm -rf /var/lib/apt/lists/*

# Mounted, not copied: the archives leave no layer behind.
RUN --mount=type=bind,source=ci/offline,target=/mnt/offline \
    sh /mnt/offline/install.sh full

RUN --mount=type=bind,source=docker/requirements.txt,target=/mnt/requirements.txt \
    pip install --no-cache-dir --root-user-action=ignore -r /mnt/requirements.txt \
 && pip check

# /runner: where AWX puts the job. Group 0 may write, for a platform that runs
# the container under another account.
RUN useradd --uid 1000 --gid 0 --create-home runner \
 && mkdir -p /runner /work \
 && chmod 0775 /runner /work /home/runner

ENV PATH=/opt/node/bin:$PATH \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# root, as the CI jobs need (ci/offline/install.sh installs again). No
# entrypoint: AWX and GitLab give their own command.
WORKDIR /work
CMD ["bash"]
