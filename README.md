# cloud-results

Written by `.github/workflows/cloud-results.yml` on main, and by nothing else: after each run of aws.yml, gke.yml and aks.yml on main, the run's own record and the results it uploaded, checked against the digest GitHub reported and signed by that workflow (ADR 25). Nothing here is edited by hand, and a record is never replaced.

Each directory holds `record.json`, its signature `record.json.sigstore.json`, and the run's artifact when it uploaded one. The record names the artifact's sha256, so the one signature covers both:

```sh
cosign verify-blob record.json --bundle record.json.sigstore.json \
  --certificate-identity https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/.github/workflows/cloud-results.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
sha256sum e2e-results-*.zip   # the value record.json gives as artifact.sha256
```

| Cloud | Run | Started by | Ended | Date | Results kept |
|---|---|---|---|---|---|
| gke | [53130708568](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/53130708568) | schedule | success | 2027-01-01 | [gke/53130708568-1](gke/53130708568-1), 14540 bytes |
| aws | [52943064924](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/52943064924) | schedule | success | 2026-12-31 | [aws/52943064924-1](aws/52943064924-1), 35102 bytes |
| aks | [52511587459](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/52511587459) | schedule | success | 2026-12-29 | [aks/52511587459-1](aks/52511587459-1), 14722 bytes |
| gke | [51772297576](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/51772297576) | schedule | success | 2026-12-25 | [gke/51772297576-1](gke/51772297576-1), 14571 bytes |
| aws | [51554920412](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/51554920412) | schedule | success | 2026-12-24 | [aws/51554920412-1](aws/51554920412-1), 35937 bytes |
| aks | [51036869537](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/51036869537) | schedule | success | 2026-12-22 | [aks/51036869537-1](aks/51036869537-1), 14663 bytes |
| aws | [50586917147](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/50586917147) | workflow_dispatch | success | 2026-12-20 | [aws/50586917147-1](aws/50586917147-1), 31385 bytes |
| aws | [50584101329](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/50584101329) | workflow_dispatch | failure | 2026-12-20 | the run uploaded no e2e-results-aws |
| gke | [50269248231](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/50269248231) | schedule | success | 2026-12-18 | [gke/50269248231-1](gke/50269248231-1), 14461 bytes |
| aws | [50014648837](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/50014648837) | schedule | success | 2026-12-17 | [aws/50014648837-1](aws/50014648837-1), 34829 bytes |
| aks | [49676596926](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49676596926) | schedule | success | 2026-12-15 | [aks/49676596926-1](aks/49676596926-1), 14599 bytes |
| aws | [49652174690](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49652174690) | workflow_dispatch | success | 2026-12-15 | [aws/49652174690-1](aws/49652174690-1), 30769 bytes |
| aws | [49629360411](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49629360411) | workflow_dispatch | failure | 2026-12-15 | [aws/49629360411-1](aws/49629360411-1), 1358 bytes |
| aws | [49624175951](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49624175951) | workflow_dispatch | failure | 2026-12-15 | [aws/49624175951-1](aws/49624175951-1), 1018 bytes |
| aws | [49610265367](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49610265367) | workflow_dispatch | success | 2026-12-15 | [aws/49610265367-1](aws/49610265367-1), 14718 bytes |
| gke | [48861351799](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/48861351799) | schedule | success | 2026-12-11 | [gke/48861351799-1](gke/48861351799-1), 14469 bytes |
| aws | [48602312969](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/48602312969) | schedule | success | 2026-12-10 | [aws/48602312969-1](aws/48602312969-1), 18923 bytes |
| aks | [48086196034](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/48086196034) | schedule | success | 2026-12-08 | [aks/48086196034-1](aks/48086196034-1), 14580 bytes |
| gke | [47347118127](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/47347118127) | schedule | success | 2026-12-04 | [gke/47347118127-1](gke/47347118127-1), 14452 bytes |
| aws | [47260335924](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/47260335924) | schedule | success | 2026-12-04 | [aws/47260335924-1](aws/47260335924-1), 19233 bytes |
| aws | [47166029051](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/47166029051) | workflow_dispatch | success | 2026-12-03 | [aws/47166029051-1](aws/47166029051-1), 15036 bytes |
| aks | [46901882331](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46901882331) | workflow_dispatch | success | 2026-12-02 | [aks/46901882331-1](aks/46901882331-1), 823 bytes |
| aks | [46754022960](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46754022960) | schedule | success | 2026-12-01 | [aks/46754022960-1](aks/46754022960-1), 14677 bytes |
| gke | [46000020626](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46000020626) | schedule | success | 2026-11-27 | [gke/46000020626-1](gke/46000020626-1), 14450 bytes |
| aws | [45811111287](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/45811111287) | schedule | success | 2026-11-26 | [aws/45811111287-1](aws/45811111287-1), 18752 bytes |
| aks | [45411463107](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/45411463107) | schedule | success | 2026-11-24 | [aks/45411463107-1](aks/45411463107-1), 14595 bytes |
| aks | [44982327300](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/44982327300) | workflow_dispatch | success | 2026-11-22 | [aks/44982327300-1](aks/44982327300-1), 823 bytes |
| gke | [44730611208](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/44730611208) | schedule | success | 2026-11-20 | [gke/44730611208-1](gke/44730611208-1), 14461 bytes |
| aws | [44508640877](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/44508640877) | schedule | success | 2026-11-19 | [aws/44508640877-1](aws/44508640877-1), 18994 bytes |
| aks | [44082616399](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/44082616399) | schedule | success | 2026-11-17 | [aks/44082616399-1](aks/44082616399-1), 14587 bytes |
| gke | [43688573817](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43688573817) | workflow_dispatch | success | 2026-11-15 | [gke/43688573817-1](gke/43688573817-1), 14337 bytes |
| aks | [43688168138](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43688168138) | workflow_dispatch | success | 2026-11-15 | [aks/43688168138-1](aks/43688168138-1), 822 bytes |
| aks | [43482241992](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43482241992) | workflow_dispatch | failure | 2026-11-13 | [aks/43482241992-1](aks/43482241992-1), 850 bytes |
| aks | [43475307852](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43475307852) | workflow_dispatch | failure | 2026-11-13 | the run uploaded no e2e-results-aks |
| aks | [43471274808](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43471274808) | workflow_dispatch | success | 2026-11-13 | [aks/43471274808-1](aks/43471274808-1), 823 bytes |
| aks | [43460974068](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43460974068) | workflow_dispatch | success | 2026-11-13 | [aks/43460974068-1](aks/43460974068-1), 14489 bytes |
| aks | [43453166590](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43453166590) | workflow_dispatch | failure | 2026-11-13 | the run uploaded no e2e-results-aks |
| gke | [43414580093](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43414580093) | schedule | success | 2026-11-13 | [gke/43414580093-1](gke/43414580093-1), 14361 bytes |
| aws | [43199517532](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/43199517532) | schedule | success | 2026-11-12 | [aws/43199517532-1](aws/43199517532-1), 18894 bytes |
| aks | [42849220831](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42849220831) | workflow_dispatch | success | 2026-11-10 | [aks/42849220831-1](aks/42849220831-1), 733 bytes |
| aks | [42809539539](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42809539539) | schedule | success | 2026-11-10 | [aks/42809539539-1](aks/42809539539-1), 732 bytes |
| aws | [42656218231](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42656218231) | workflow_dispatch | success | 2026-11-09 | [aws/42656218231-1](aws/42656218231-1), 17517 bytes |
| gke | [42486527431](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42486527431) | workflow_dispatch | success | 2026-11-08 | [gke/42486527431-1](gke/42486527431-1), 14326 bytes |
| gke | [42484106156](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42484106156) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| gke | [42466101688](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42466101688) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| gke | [42464979053](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42464979053) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| gke | [42464823790](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42464823790) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| gke | [42460477924](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42460477924) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| aws | [42460476500](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42460476500) | workflow_dispatch | success | 2026-11-08 | [aws/42460476500-1](aws/42460476500-1), 14254 bytes |
| aws | [42458107487](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42458107487) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-aws |
| gke | [42458041663](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42458041663) | workflow_dispatch | failure | 2026-11-08 | the run uploaded no e2e-results-gke |
| aws | [42454075898](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42454075898) | workflow_dispatch | failure | 2026-11-08 | [aws/42454075898-1](aws/42454075898-1), 14235 bytes |
| gke | [42206932411](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42206932411) | schedule | success | 2026-11-06 | [gke/42206932411-1](gke/42206932411-1), 13005 bytes |
| aws | [42036957092](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42036957092) | workflow_dispatch | failure | 2026-11-05 | [aws/42036957092-1](aws/42036957092-1), 13591 bytes |
| aws | [42005832115](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42005832115) | schedule | failure | 2026-11-05 | [aws/42005832115-1](aws/42005832115-1), 13527 bytes |
| gke | [41699633766](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41699633766) | workflow_dispatch | success | 2026-11-03 | [gke/41699633766-1](gke/41699633766-1), 13031 bytes |
| aks | [41626192017](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41626192017) | schedule | success | 2026-11-03 | [aks/41626192017-1](aks/41626192017-1), 735 bytes |
| gke | [41038578800](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41038578800) | schedule | failure | 2026-10-30 | the run uploaded no e2e-results-gke |
| aks | [41007916564](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41007916564) | workflow_dispatch | failure | 2026-10-30 | [aks/41007916564-1](aks/41007916564-1), 746 bytes |
| aks | [41003911049](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41003911049) | workflow_dispatch | failure | 2026-10-30 | the run uploaded no e2e-results-aks |
| aks | [41003898696](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41003898696) | workflow_dispatch | success | 2026-10-30 | [aks/41003898696-1](aks/41003898696-1), 735 bytes |
| aks | [41001631612](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/41001631612) | workflow_dispatch | failure | 2026-10-30 | [aks/41001631612-1](aks/41001631612-1), 735 bytes |
| aws | [40995734934](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40995734934) | workflow_dispatch | success | 2026-10-30 | [aws/40995734934-1](aws/40995734934-1), 16061 bytes |
| aws | [40845619217](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40845619217) | schedule | failure | 2026-10-29 | the run uploaded no e2e-results-aws |
| gke | [40571490437](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40571490437) | workflow_dispatch | success | 2026-10-27 | [gke/40571490437-1](gke/40571490437-1), 762 bytes |
| gke | [40563292517](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40563292517) | workflow_dispatch | success | 2026-10-27 | [gke/40563292517-1](gke/40563292517-1), 13024 bytes |
| gke | [40560466605](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40560466605) | workflow_dispatch | failure | 2026-10-27 | [gke/40560466605-1](gke/40560466605-1), 769 bytes |
| gke | [40555921881](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40555921881) | workflow_dispatch | success | 2026-10-27 | [gke/40555921881-1](gke/40555921881-1), 761 bytes |
| gke | [40550142699](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40550142699) | workflow_dispatch | failure | 2026-10-27 | the run uploaded no e2e-results-gke |
| aws | [40168111062](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40168111062) | workflow_dispatch | success | 2026-10-25 | [aws/40168111062-1](aws/40168111062-1), 9915 bytes |
| aws | [40161497976](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40161497976) | workflow_dispatch | failure | 2026-10-25 | [aws/40161497976-1](aws/40161497976-1), 8788 bytes |
| aws | [40052214040](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40052214040) | workflow_dispatch | success | 2026-10-24 | [aws/40052214040-1](aws/40052214040-1), 12307 bytes |
| aws | [40048612675](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40048612675) | workflow_dispatch | failure | 2026-10-24 | the run uploaded no e2e-results-aws |
| aws | [39914708816](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39914708816) | workflow_dispatch | success | 2026-10-23 | [aws/39914708816-1](aws/39914708816-1), 10660 bytes |
| aws | [39905417932](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39905417932) | workflow_dispatch | success | 2026-10-23 | [aws/39905417932-1](aws/39905417932-1), 10672 bytes |
| aws | [39898005905](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39898005905) | workflow_dispatch | failure | 2026-10-23 | [aws/39898005905-1](aws/39898005905-1), 10725 bytes |
| aws | [39893082349](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39893082349) | workflow_dispatch | failure | 2026-10-23 | [aws/39893082349-1](aws/39893082349-1), 9049 bytes |
| aws | [39744285464](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39744285464) | schedule | success | 2026-10-22 | [aws/39744285464-1](aws/39744285464-1), 9283 bytes |
| aws | [39700915485](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39700915485) | workflow_dispatch | success | 2026-10-22 | [aws/39700915485-1](aws/39700915485-1), 9281 bytes |
| aws | [39636241165](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39636241165) | workflow_dispatch | success | 2026-10-21 | [aws/39636241165-1](aws/39636241165-1), 630 bytes |
| aws | [39632816543](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39632816543) | workflow_dispatch | failure | 2026-10-21 | [aws/39632816543-1](aws/39632816543-1), 648 bytes |
| aws | [39624648738](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39624648738) | workflow_dispatch | failure | 2026-10-21 | the run uploaded no e2e-results-aws |
