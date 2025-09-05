import sqlite3

def upgrade():
    conn = sqlite3.connect("wahab_pos.db")
    cur = conn.cursor()

    # check if 'advance' column exists
    cur.execute("PRAGMA table_info(records)")
    columns = [info[1] for info in cur.fetchall()]

    if "advance" not in columns:
        cur.execute("ALTER TABLE records ADD COLUMN advance REAL DEFAULT 0.0")
        print("✅ 'advance' column added.")
    else:
        print("ℹ️ 'advance' column already exists, skipping.")

    conn.commit()
    conn.close()

if __name__ == "__main__":
    upgrade()
