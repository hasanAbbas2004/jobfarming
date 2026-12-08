# Plain files are the only data store

The profile is YAML files and each job is a folder. There is no database, not even a derived index. Users and Claude can read and edit everything directly, diffs are meaningful, and a backup is a folder copy. A database would add a second source of truth that every prompt and command would have to keep in sync. If lookups ever get slow, add an index derived from the files that can be rebuilt at any time, but never make it the place where data lives.
