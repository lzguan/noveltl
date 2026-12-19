# VPS Setup for Dummies (Ubuntu / Debian)

A step-by-step beginner guide to taking a brand-new Linux VPS from scratch to ready for [editor/README.md](./editor/README.md) or [reader/README.md](./reader/README.md). Works on any provider (Hetzner, DigitalOcean, Vultr, Linode, etc.).

Commands are clearly labeled **On your computer** (your local terminal) or **On the VPS** (your SSH terminal on the server — `(as root)` vs `(as deploy)` refers to which username is shown before `@` in the prompt, e.g. `root@...` vs `deploy@...`).

---

## 1. Create an SSH key (on your computer)

An SSH key lets you log into your server without typing a server password (much safer against bots). You only need one keypair on your computer — you can reuse the same key for both Editor and Reader servers.

First check if you already have a key (`ls ~/.ssh/id_ed25519.pub`): if it prints a file path, skip `ssh-keygen` and jump straight to `cat` below. If it says "No such file or directory", generate one:

**On your computer:**

```bash
ssh-keygen -t ed25519 -C "noveltl-vps"
```

- When asked where to save it, press **Enter** to accept the default (`~/.ssh/id_ed25519`).
- When asked for a passphrase, enter one (recommended — protects the key if your laptop is stolen) or press **Enter** twice for none.

Print your **public** key (safe to share — never share the private key without `.pub`):

```bash
cat ~/.ssh/id_ed25519.pub
```

Copy the single line it prints (starts with `ssh-ed25519 ...`).

---

## 2. Rent a VPS and attach your SSH key

In your VPS provider's dashboard (e.g. Hetzner Cloud, DigitalOcean):

1. Pick **Ubuntu 24.04** (or Debian 12).
   - **Editor:** 2 vCPU / 4 GB RAM / 40 GB SSD
   - **Reader:** 1 vCPU / 1–2 GB RAM / 20 GB SSD
2. In the **SSH Keys** section during server creation, paste the `ssh-ed25519 ...` public key you copied in Step 1. *(Avoid pasting keys into your provider's browser-based console window later — web consoles often mangle shifted characters like `+` or drop letters.)*
3. Create the server and copy its **IPv4 address** (e.g. `203.0.113.10`).

---

## 3. Add a shortcut in `~/.ssh/config` (on your computer)

So you can type `ssh noveltl-editor` instead of memorizing IP addresses, open (or create) `~/.ssh/config` **on your computer** and add:

```sshconfig
Host noveltl-editor
    HostName <VPS_IP>
    User deploy
```

*(Replace `<VPS_IP>` with your server's IPv4 address. For a Reader server, add a second block named `Host noveltl-reader`.)*

---

## 4. Create a non-root `deploy` user (on the VPS)

Running everything as `root` is risky. Create a normal `deploy` user that can use `sudo` when needed.

**On your computer**, log into the brand-new server as `root` (or open your VPS provider's browser console — usually a terminal/shell icon on the server page — if you didn't attach your SSH key in Step 2):

```bash
ssh root@<VPS_IP>
```

*(Type `yes` when asked to trust the server's fingerprint on first connect. Once `deploy` is set up below, you'll log in as `deploy` via `ssh noveltl-editor` instead.)*

**On the VPS (as `root`):**

```bash
apt update && apt upgrade -y
adduser deploy
```

- Enter a password for `deploy` (you'll use this for `sudo` commands; save it in a password manager).
- Press **Enter** through Full Name / Room Number / Phone / Other, then type `Y`.

Give `deploy` admin (`sudo`) privileges and copy your `authorized_keys` file over from `root`:

```bash
usermod -aG sudo deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
install -m 600 -o deploy -g deploy /root/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys
```

*(If you didn't attach an SSH key during server creation and logged in with a root password instead, run `ssh-copy-id deploy@<VPS_IP>` from **your computer** instead of the `install` lines.)*

### Verify `deploy` login before continuing

Leave your `root` terminal open and open a **second terminal on your computer**:

```bash
ssh noveltl-editor
sudo whoami
```

- It should **not** prompt `deploy@<VPS_IP>'s password:` — if it does, your SSH key wasn't matched (don't proceed to Step 5 until key login works, or you'll lock yourself out). *(If you set a passphrase in Step 1, seeing `Enter passphrase for key '.../id_ed25519':` is normal and means your key is working.)*
- `sudo whoami` will ask for your `deploy` password and print `root`.

Once both work, type `exit` in the old `root` terminal and do all remaining steps in your `deploy` terminal.

---

## 5. Lock down SSH (on the VPS)

Public servers get hammered by automated password-guessing bots within minutes of booting. Turn off password logins and direct `root` SSH login so only your SSH key works.

**On the VPS (as `deploy`):**

```bash
sudo tee /etc/ssh/sshd_config.d/00-hardening.conf > /dev/null <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
EOF

sudo sshd -t && sudo systemctl restart ssh
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication) '
```

*(The filename starts with `00-` because OpenSSH uses **first-match-wins**, so `00-` overrides any `50-cloud-init.conf` your cloud provider created.)*

Verify the last command prints:

```text
permitrootlogin no
pubkeyauthentication yes
passwordauthentication no
kbdinteractiveauthentication no
```

Test `ssh noveltl-editor` in a second terminal one more time to be 100% sure you can still log in.

---

## 6. Add swap, auto-updates, and Docker (on the VPS)

- **Swapfile (2 GB):** gives Linux emergency overflow memory on disk so a temporary spike doesn't crash Postgres.
- **`unattended-upgrades`:** automatically installs OS security patches.
- **Docker + `docker` group:** lets `deploy` run `docker compose` without `sudo`.

**On the VPS (as `deploy`):**

```bash
# Create and enable a 2 GB swapfile that persists across reboots
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Install automatic security updates, git, openssl, and curl
sudo apt install -y unattended-upgrades git openssl curl
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

# Install Docker Engine + Docker Compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

Log out and reconnect so the new `docker` group takes effect:

```bash
exit
```

**On your computer:** `ssh noveltl-editor`

**On the VPS (as `deploy`):** verify Docker and swap work, and create `/opt/noveltl` owned by `deploy`:

```bash
free -h                  # should show ~2.0Gi under Swap
docker compose version   # should print version without needing sudo
sudo mkdir -p /opt/noveltl && sudo chown deploy:deploy /opt/noveltl
```

---

## 7. Open firewall ports and point your domain

### Firewall (in your VPS provider's dashboard)

Create a **Cloud Firewall** (e.g. Hetzner Cloud → **Firewalls → Create Firewall**) and attach it to your server:

- **Inbound rules** (allow from Any IPv4 & Any IPv6):
  - `TCP` port `22` — SSH
  - `TCP` port `80` — HTTP (used by Caddy to issue HTTPS certificates and redirect to HTTPS)
  - `TCP` port `443` — HTTPS
  - `UDP` port `443` — HTTP/3
- **Outbound rules:** keep default (Allow all — needed to pull Docker images, call LLM APIs, and get TLS certs).

*(Prefer your provider's cloud firewall over relying on `ufw` alone, because Docker modifies `iptables` directly and bypasses `ufw` rules for published ports.)*

### DNS (in your domain registrar / Cloudflare)

1. Add an **`A` record** pointing your chosen hostname (e.g. `edit` for `edit.example.com`) to `<VPS_IP>`.
2. If you use **Cloudflare** with the orange-cloud proxy enabled, go to **SSL/TLS → Overview** and set encryption mode to **Full (strict)**. *(Leaving Cloudflare on "Flexible" causes an infinite redirect loop with Caddy.)*

Your VPS is now ready — continue to [editor/README.md](./editor/README.md) or [reader/README.md](./reader/README.md).

---

## 8. Optional: Automatic redeploys from GitHub Actions

Once you've deployed Editor or Reader at least once using **Option A** (GitHub sparse-checkout, so `/opt/noveltl/deploy/<service>/ci-deploy.sh` is in a Git checkout on the VPS), you can let GitHub Actions automatically deploy merges to `master`. *(If you are deploying from a fork, also update `github.repository == 'lzguan/noveltl'` in `.github/workflows/deploy-editor.yml` and/or `.github/workflows/deploy-reader.yml` to your own `owner/repo`.)*

The steps below use **Editor** as the example; for **Reader**, repeat with the Reader values in the table below (each VPS should have its own separate deploy key):

| Setting | Editor | Reader |
| --- | --- | --- |
| SSH host alias | `noveltl-editor` | `noveltl-reader` |
| Forced command | `/opt/noveltl/deploy/editor/ci-deploy.sh` | `/opt/noveltl/deploy/reader/ci-deploy.sh` |
| GitHub Environment | `editor-prod` | `reader-prod` |
| Secret prefix | `EDITOR_VPS_*` | `READER_VPS_*` |

1. **On your computer**, generate a separate passwordless SSH key just for GitHub Actions:
   ```bash
   ssh-keygen -t ed25519 -N "" -C "gha-deploy-editor" -f /tmp/gha_deploy_editor
   ```
2. **On your computer**, add its public key to the VPS with a restriction so that whenever GitHub connects with this key, the server *only* runs `ci-deploy.sh` (it can never open a shell or run any other command):
   ```bash
   printf 'restrict,command="/opt/noveltl/deploy/editor/ci-deploy.sh" %s\n' "$(cat /tmp/gha_deploy_editor.pub)" \
     | ssh noveltl-editor 'cat >> ~/.ssh/authorized_keys'
   ```
3. **On GitHub**, open your repo → **Settings → Environments → New environment → `editor-prod`** (or `reader-prod`), and add 4 **Environment secrets** (replacing `EDITOR_VPS_` with `READER_VPS_` for Reader):
   - `EDITOR_VPS_HOST`: `<VPS_IP>`
   - `EDITOR_VPS_USER`: `deploy`
   - `EDITOR_VPS_SSH_KEY`: the entire output of `cat /tmp/gha_deploy_editor`
   - `EDITOR_VPS_KNOWN_HOSTS`: run this **on your computer** (reads the host key over your already-authenticated SSH session rather than unauthenticated `ssh-keyscan`) and paste its output:
     ```bash
     printf '%s %s\n' "<VPS_IP>" "$(ssh noveltl-editor 'cat /etc/ssh/ssh_host_ed25519_key.pub' | awk '{print $1, $2}')"
     ```
4. **On your computer**, delete the temporary key files:
   ```bash
   rm /tmp/gha_deploy_editor /tmp/gha_deploy_editor.pub
   ```
