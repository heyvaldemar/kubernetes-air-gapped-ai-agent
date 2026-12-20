# 8. One signed file across the gap

- Status: accepted
- Date: 2026-10-18

## Context

Until now the registry inside was seeded from the internet on the same host, and the boundary closed afterwards. That proves the cluster runs with no route out. It does not show how anything reaches a site that never had one. There, everything arrives as a file carried across: through a data diode, on removable media, through a transfer service with its own review. Whatever crosses has to be checked on the inside by someone who did not build it, before any of it is loaded.

## Decision

- **Everything the cluster runs crosses as one file.** `scripts/bundle.sh create`, on the connected side, copies every repository and tag of the staging registry into OCI layouts, with what refers to each image (the model's signature travels with the model), puts the admission chart beside them, writes a SHA256SUMS over every file, and tars it all with sorted names, no times and no owners.
- **The file is signed with the operator's key, with no transparency log.** A site that cannot reach a log cannot check one; the key is what its policy already trusts for the model. What is signed is the file's sha256 (`bundle.tar.sha256`, amended 2026-10-24): cosign reads a blob it signs or verifies into memory, about twice its size, and a bundle carrying the GPU's larger model (ADR 19) is 11 GB on a runner with 16 GB of memory. Run 40048612675 was killed signing it. `sha256sum` reads any size in constant memory, and a file with one byte changed has another sha256, so the check is the same.
- **On the inside, the signature first, the checksums second, then the load.** `scripts/bundle.sh load` reads nothing from a file unless the operator's signature over its sha256 verifies against the operator's public key and the file has that sha256, and loads nothing from one whose checksums inside do not match.
- **The e2e run goes through exactly that path.** After the bundle is made, the staging registry is replaced by an empty one, the chart is deleted, and the boundary closes. The acceptance test (`tests/e2e/run.sh`, check 10) proves that the registry inside held nothing when the file was loaded, that it now holds exactly what the file carried, tag by tag and by digest, and that the same file with one byte changed is refused and loads nothing.

## Consequences

- A release ships as a file a customer can verify with one command and a public key, and a hash read to them over a second channel.
- The run's disk use peaks at three copies of everything; the script deletes its staging layouts once the file is signed, and the copied blobs once they are in the registry.
- The bundle needs GNU tar and coreutils, like `close` needs iptables: the connected side and the inside are Linux.

## Alternatives

- **Zarf.** A complete air-gap packager, and the one a reviewer from that world will ask about. By default `zarf init` seeds a registry inside the cluster and installs the Zarf Agent, a mutating webhook that points image references at that registry. Zarf's documentation (read 2026-12-16) says how much of that a site with its own may leave out. The registry: `zarf init` with the `--registry-*` flags uses one that already exists and deploys none ([Using External Registries](https://docs.zarf.dev/ref/init-package/#using-external-registries)). The agent: it is one of an init package's core components, and it can be told to mutate only what is labeled for it (`--agent-mutation-policy labeled`, [Agent Mutation Rules](https://docs.zarf.dev/ref/init-package/#agent-mutation-rules)). And `zarf package mirror-resources` copies a package's images into a registry named on its command line ([command reference](https://docs.zarf.dev/commands/zarf_package_mirror-resources/)), a use the [FAQ](https://docs.zarf.dev/faq/) names apart from Kubernetes. So the choice here is not forced by what Zarf installs. The bundle is made with `oras` and `cosign` because this repository already has a registry with a name of its own and admission it can explain line by line, both tools are already in the toolchain, and `oras` copies each image with what refers to it, so a signature crosses beside the image it signs and the policy inside reads it there (above). A packager on top would be one more tool to pin and one more format to explain, for a copy these two already make. Amended 2026-12-16: this entry said that Zarf brings its own registry and webhook, with no word that a site may keep its own.
- **Hauler.** Close to what this script does, with charts and files as first-class content. One more tool to pin and trust; `oras` and `cosign` are already in the toolchain and do the two halves.
- **Seeding the inside registry over a temporary connection.** That is what the run did before. It is the step a real site does not have.

## How to explain this to a customer

Everything we install arrives as one file, with its fingerprint signed by us. Before it goes anywhere near your cluster, your side checks two things with a public key we gave you in advance: that we signed that fingerprint, and that the file still has it, so not one byte changed on the way. If either check fails, nothing is loaded. Our test does the same every day, including with a file we damaged on purpose.
