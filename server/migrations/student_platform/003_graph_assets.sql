ALTER TABLE learning_uploads ADD COLUMN class_id INTEGER REFERENCES school_org_classes(id);
ALTER TABLE learning_uploads ADD COLUMN uploaded_by TEXT;
ALTER TABLE learning_uploads ADD COLUMN book_id TEXT;
CREATE TABLE learning_figures(id TEXT PRIMARY KEY,item_id TEXT NOT NULL REFERENCES learning_items(id), input_version INTEGER NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL, sha256 TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE learning_node_links(id INTEGER PRIMARY KEY,item_id TEXT NOT NULL REFERENCES learning_items(id),input_version INTEGER NOT NULL,graph_version TEXT NOT NULL,node_id TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('related','error')),evidence TEXT NOT NULL,source TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX learning_nodes_item ON learning_node_links(item_id,input_version);
