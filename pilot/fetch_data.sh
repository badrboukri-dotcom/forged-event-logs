#!/bin/sh
# Download the three public event logs from 4TU.ResearchData into ../data/<log>/log.xes.gz and
# check their SHA-256. The logs are under the 4TU General Terms of Use: do not redistribute them
# with the paper's code; this script fetches them by DOI instead.
#   Sepsis   10.4121/uuid:915d2bfb-7e84-49ad-a286-dc35f063a460
#   BPIC2012 10.4121/uuid:3926db30-f712-4394-aebc-75976070e91f
#   RTFM     10.4121/uuid:270fd440-1057-4fb9-89a9-b699b47990f5
set -eu
D="$(cd "$(dirname "$0")/.." && pwd)/data"
UA="dataset-fetch/1.0"
get() {  # name url sha256
  mkdir -p "$D/$1"
  [ -f "$D/$1/log.xes.gz" ] || curl -s -f -L -A "$UA" -o "$D/$1/log.xes.gz" "$2"
  echo "$3  $D/$1/log.xes.gz" | shasum -a 256 -c -
}
get Sepsis   "https://data.4tu.nl/file/33632f3c-5c48-40cf-8d8f-2db57f5a6ce7/643dccf2-985a-459e-835c-a82bce1c0339" 709c52340306415952811b9b9c5dc6bcc8f8d47d583eba39df9a538459dc543a
get BPIC2012 "https://data.4tu.nl/file/533f66a4-8911-4ac7-8612-1235d65d1f37/3276db7f-8bee-4f2b-88ee-92dbffb5a893" 5cd9cc16b9bcb20bd4aae45666a5d87479ddbf47e6371618b6ad217174cecdf3
get RTFM     "https://data.4tu.nl/file/806acd1a-2bf2-4e39-be21-69b8cad10909/b234b06c-4d4f-4055-9f14-6218e3906d82" dc9e0e65c964c8ce2a720687ecf17d8204a5cced5db2267c717ed39ada665da8
