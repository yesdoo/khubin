#!/bin/bash
# wait.sh URL SECONDS [CONTAINER]: until a server answers at all
for i in $(seq "$2"); do
  c=$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$1" || true)
  [ "$c" != 000 ] && { echo "answers after $i s: $c"; exit 0; }
  [ -n "$3" ] && [ -z "$(docker ps -q -f name="$3")" ] && { echo "the container has ended"; docker logs "$3" 2>&1 | tail -40; exit 1; }
  sleep 1
done
echo "no answer in $2 s"; [ -n "$3" ] && docker logs "$3" 2>&1 | tail -40; exit 1
