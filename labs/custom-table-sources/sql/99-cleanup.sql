-- Removes everything the lab created in ClickHouse. The ClickStack sources,
-- saved search and dashboard are deleted in the UI (README, Cleanup).
DROP DATABASE IF EXISTS vector_sources_lab;
