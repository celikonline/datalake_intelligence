#!/bin/bash
# Derby şeması yalnız ilk açılışta kurulur.
if [ -d /metastore/db ]; then export IS_RESUME=true; fi
exec /entrypoint.sh
