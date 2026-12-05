
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_SERVERS = [
    ("Cloudflare", "1.1.1.1", "1.0.0.1"),
    ("Google", "8.8.8.8", "8.8.4.4"),
    ("Quad9", "9.9.9.9", "149.112.112.112"),
    ("AdGuard", "94.140.14.14", "94.140.15.15"),
    ("OpenDNS", "208.67.222.222", "208.67.220.220"),
]

class DNSDatabase:
    def __init__(self, db_name=os.path.join(BASE_DIR, "dns_servers.db")):
        self.conn = sqlite3.connect(db_name)
        self.create_table()
        self.seed_defaults()

    def seed_defaults(self):
        with self.conn:
            if self.conn.execute("SELECT COUNT(*) FROM servers").fetchone()[0] == 0:
                self.conn.executemany(
                    "INSERT INTO servers (name, primary_dns, secondary_dns) VALUES (?, ?, ?)",
                    DEFAULT_SERVERS,
                )

    def create_table(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS servers (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    primary_dns TEXT NOT NULL,
                    secondary_dns TEXT
                )
            """)

    def add_dns(self, name, primary_dns, secondary_dns=None):
        with self.conn:
            self.conn.execute(
                "INSERT INTO servers (name, primary_dns, secondary_dns) VALUES (?, ?, ?)",
                (name, primary_dns, secondary_dns)
            )

    def get_dns_servers(self):
        with self.conn:
            return self.conn.execute("SELECT name, primary_dns, secondary_dns FROM servers").fetchall()

    def remove_dns(self, name):
        with self.conn:
            self.conn.execute("DELETE FROM servers WHERE name = ?", (name,))
