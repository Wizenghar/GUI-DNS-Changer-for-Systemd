import ipaddress
import os
import subprocess
import threading

import customtkinter as ctk
from CTkMessagebox import CTkMessagebox
from database import DNSDatabase

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SKIP_TYPES = {"loopback", "bridge", "tun", "wireguard", "vpn"}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def active_connections():
    """Return [(name, device)] for active real network connections."""
    out = run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "con", "show", "--active"])
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "nmcli failed")
    conns = []
    for line in out.stdout.splitlines():
        # nmcli -t escapes ':' inside fields as '\:'
        parts = line.replace("\\:", "\0").split(":")
        if len(parts) < 3:
            continue
        name, ctype, dev = (p.replace("\0", ":") for p in parts[:3])
        if ctype.split("-")[-1] in SKIP_TYPES or ctype in SKIP_TYPES:
            continue
        conns.append((name, dev))
    return conns


def apply_dns(servers):
    """servers: list of DNS addresses; empty list resets to automatic (DHCP)."""
    v4 = [s for s in servers if s and ":" not in s]
    v6 = [s for s in servers if s and ":" in s]
    auto = not servers
    conns = active_connections()
    if not conns:
        raise RuntimeError("Aktif ağ bağlantısı bulunamadı.")
    for name, dev in conns:
        cmd = ["nmcli", "con", "mod", name,
               "ipv4.dns", " ".join(v4), "ipv4.ignore-auto-dns", "no" if auto else "yes"]
        if auto or v6:
            cmd += ["ipv6.dns", " ".join(v6), "ipv6.ignore-auto-dns", "no" if auto else "yes"]
        out = run(cmd)
        if out.returncode != 0:
            raise RuntimeError(f"{name}: {out.stderr.strip()}")
        # Apply without disconnecting; fall back to reconnect if reapply fails
        if run(["nmcli", "dev", "reapply", dev]).returncode != 0:
            out = run(["nmcli", "con", "up", name])
            if out.returncode != 0:
                raise RuntimeError(f"{name}: {out.stderr.strip()}")
    return [n for n, _ in conns]


def current_dns():
    try:
        conns = active_connections()
    except RuntimeError:
        return "?"
    result = []
    for _, dev in conns:
        out = run(["nmcli", "-g", "IP4.DNS,IP6.DNS", "dev", "show", dev])
        for line in out.stdout.splitlines():
            result += [x.strip() for x in line.split("|") if x.strip()]
    return ", ".join(dict.fromkeys(result)) or "—"


class DNSChangerApp(ctk.CTk):
    def __init__(self, db):
        super().__init__()
        self.db = db

        self.title("DNS Changer")
        self.geometry("420x640")
        self.minsize(380, 560)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme(os.path.join(BASE_DIR, "theme", "green.json"))

        self.dark_mode = True
        self.busy = False

        self.create_widgets()
        self.refresh_profiles()
        self.refresh_current()

    def create_widgets(self):
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=20, pady=10)
        top.grid_columnconfigure(1, weight=1)

        def about():
            CTkMessagebox(title="About", message="Made By Hosein Salmani\n\nLicensed Under GPL v.3",
                          icon="info", option_1="OK")
        ctk.CTkButton(top, text="?", width=40, height=40, font=("Arial", 20, "bold"),
                      command=about).grid(row=0, column=0, sticky="w")
        self.mode_button = ctk.CTkButton(top, text="Light Mode", width=60, height=40,
                                         command=self.toggle_mode)
        self.mode_button.grid(row=0, column=2, sticky="e")

        # Current DNS
        self.current_label = ctk.CTkLabel(self, text="Şu anki DNS: …", font=("Arial", 15, "bold"),
                                          wraplength=380)
        self.current_label.grid(row=1, column=0, padx=20, pady=(0, 10))

        # One-click profile buttons
        self.profiles_frame = ctk.CTkScrollableFrame(self, label_text="Tek tıkla uygula")
        self.profiles_frame.grid(row=2, column=0, sticky="nsew", padx=20, pady=5)
        self.profiles_frame.grid_columnconfigure(0, weight=1)

        # Add / remove
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=20, pady=10)
        bottom.grid_columnconfigure((0, 1), weight=1)

        self.dns_name_entry = ctk.CTkEntry(bottom, placeholder_text="DNS Name")
        self.dns_name_entry.grid(row=0, column=0, columnspan=2, padx=5, pady=5, sticky="ew")
        self.primary_dns_entry = ctk.CTkEntry(bottom, placeholder_text="Primary DNS")
        self.primary_dns_entry.grid(row=1, column=0, padx=5, pady=5, sticky="ew")
        self.secondary_dns_entry = ctk.CTkEntry(bottom, placeholder_text="Secondary DNS")
        self.secondary_dns_entry.grid(row=1, column=1, padx=5, pady=5, sticky="ew")
        for e in (self.dns_name_entry, self.primary_dns_entry, self.secondary_dns_entry):
            e.bind("<Return>", self.add_dns)
        ctk.CTkButton(bottom, text="Add", command=self.add_dns).grid(
            row=2, column=0, columnspan=2, padx=5, pady=5, sticky="ew")

        self.dns_dropdown_var = ctk.StringVar(value="Select DNS")
        self.dns_dropdown = ctk.CTkOptionMenu(bottom, variable=self.dns_dropdown_var, values=[])
        self.dns_dropdown.grid(row=3, column=0, padx=5, pady=5, sticky="ew")
        ctk.CTkButton(bottom, text="Remove", command=self.remove_dns).grid(
            row=3, column=1, padx=5, pady=5, sticky="ew")

    def toggle_mode(self):
        self.dark_mode = not self.dark_mode
        ctk.set_appearance_mode("dark" if self.dark_mode else "light")
        self.mode_button.configure(text="Light Mode" if self.dark_mode else "Dark Mode")

    def refresh_profiles(self):
        for w in self.profiles_frame.winfo_children():
            w.destroy()
        servers = self.db.get_dns_servers()
        for i, (name, primary, secondary) in enumerate(servers):
            addrs = [a for a in (primary, secondary) if a]
            ctk.CTkButton(self.profiles_frame, text=f"{name}\n{'  ·  '.join(addrs)}", height=55,
                          font=("Arial", 16, "bold"),
                          command=lambda n=name, a=addrs: self.set_dns(n, a)
                          ).grid(row=i, column=0, sticky="ew", padx=5, pady=4)
        ctk.CTkButton(self.profiles_frame, text="Varsayılan (DHCP / modem)", height=45,
                      fg_color="gray30", hover_color="gray40",
                      command=lambda: self.set_dns("Varsayılan", [])
                      ).grid(row=len(servers), column=0, sticky="ew", padx=5, pady=(10, 4))

        names = [s[0] for s in servers]
        self.dns_dropdown.configure(values=names)
        self.dns_dropdown_var.set("Select DNS")

    def refresh_current(self):
        def work():
            text = current_dns()
            self.after(0, lambda: self.current_label.configure(text=f"Şu anki DNS: {text}"))
        threading.Thread(target=work, daemon=True).start()

    def set_dns(self, name, addrs):
        if self.busy:
            return
        self.busy = True
        self.current_label.configure(text=f"{name} uygulanıyor…")

        def work():
            try:
                conns = apply_dns(addrs)
                msg, icon = f"{name} uygulandı.\n\nBağlantı: {', '.join(conns)}", "check"
            except Exception as e:
                msg, icon = f"Hata: {e}", "cancel"

            def done():
                self.busy = False
                self.refresh_current()
                CTkMessagebox(title="DNS", message=msg, icon=icon, option_1="OK")
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def add_dns(self, event=None):
        name = self.dns_name_entry.get().strip()
        primary = self.primary_dns_entry.get().strip()
        secondary = self.secondary_dns_entry.get().strip()
        if not name or not primary:
            CTkMessagebox(title="Eksik bilgi", message="İsim ve Primary DNS alanları gerekli.",
                          icon="warning", option_1="OK")
            return
        for addr in filter(None, (primary, secondary)):
            try:
                ipaddress.ip_address(addr)
            except ValueError:
                CTkMessagebox(title="Geçersiz adres", message=f"'{addr}' geçerli bir IP adresi değil.",
                              icon="cancel", option_1="OK")
                return
        if name in (s[0] for s in self.db.get_dns_servers()):
            CTkMessagebox(title="Var olan isim", message=f"'{name}' zaten listede.",
                          icon="warning", option_1="OK")
            return
        self.db.add_dns(name, primary, secondary)
        self.refresh_profiles()
        for e in (self.dns_name_entry, self.primary_dns_entry, self.secondary_dns_entry):
            e.delete(0, "end")
        self.profiles_frame._parent_canvas.yview_moveto(1.0)
        CTkMessagebox(title="Eklendi", message=f"{name} listeye eklendi.", icon="check", option_1="OK")

    def remove_dns(self):
        selected = self.dns_dropdown_var.get()
        if selected != "Select DNS":
            self.db.remove_dns(selected)
            self.refresh_profiles()


if __name__ == "__main__":
    db = DNSDatabase()
    app = DNSChangerApp(db)
    app.mainloop()
