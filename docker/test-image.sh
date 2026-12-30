#!/usr/bin/env bash
# Run INSIDE the image by docker/build.sh, the repository on /work, with no
# network: what the image must hold. Reaches no server.
set -uo pipefail
rc=0
check() {
    local what="$1" out; shift
    if out="$("$@" 2>&1)"; then echo "   ok    $what: $(printf '%s\n' "$out" | head -1)"
    else echo "   FAIL  $what"; printf '%s\n' "$out" | tail -5; rc=1; fi
}
check "ansible-core 2.15" bash -c 'ansible --version | grep -F "core 2.15."'
check ansible-lint ansible-lint --offline --version
check yamllint yamllint --version
check ansible-runner ansible-runner --version
check node node --version
check "ssh client" ssh -V
for c in curl git jq openssl sshpass unzip; do check "$c" command -v "$c"; done
check "Python packages" python3 -c 'import dulwich, kubernetes, merge3, yaml; print("dulwich kubernetes merge3 yaml")'
for c in ansible.posix community.general kubernetes.core community.okd; do
    check "$c" bash -c "ansible-galaxy collection list $c -p /usr/share/ansible/collections 2>/dev/null | grep '^$c '"
done
check "collections/requirements.yml, no network" bash ci/check-all.sh collections
check "a playbook of the collection" ansible-playbook -i inventories/aix --syntax-check \
    ansible_collections/wasevo/websphere/playbooks/traditional_jvm_start.yml
exit $rc
