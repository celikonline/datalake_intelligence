#!/bin/bash
set -e
role=$1
mkdir -p "/hadoop/dfs/$([ "$role" = namenode ] && echo name || echo data)"
if [ "$role" = namenode ] && [ ! -d /hadoop/dfs/name/current ]; then
  hdfs namenode -format -nonInteractive -clusterId dinteligence
fi
exec hdfs "$role"
