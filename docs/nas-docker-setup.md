# Running Short Editor on the NAS

This guide sets up the Short Editor container on the NAS. The clip files stay on the Mac, and the app reaches them over the SSH worker. The image is built by CI and pulled by the NAS; nothing is built on the NAS.

Placeholders used below. Replace them with your own values and never commit the real ones:

- `<mac-ip>`: the Mac's LAN IP address (a reserved address in the router is best)
- `<mac-user>`: the Mac account that owns the clips
- `<nas-user>`: the NAS admin account
- `<nas-host>`: the NAS's address, for the first database copy
- `<nas-ip>`: the NAS's LAN IP address
- `<nas-home>`: the home folder of the NAS admin account
- `<nas-data-folder>`: the NAS folder that holds the database, output, cache and backups
- `<compose-folder>`: the NAS folder that holds `docker-compose.yml` and `.env`
- `<tailscale-ip>`: the NAS's Tailscale address

The container runs as a single service. It binds only the data folder, at `/data`. It does not mount anything from the Mac.

## 1. Create the data folder with the container's owner

The container runs as user and group `1000`. The data folder must be owned by those numbers, or the app can't write its database.

```
sudo mkdir -p <nas-data-folder>
sudo chown -R 1000:1000 <nas-data-folder>
```

## 2. Set the compose variables

Put this in `<compose-folder>/.env`. Docker Compose reads it automatically from the folder that holds `docker-compose.yml`.

```
SHORT_EDITOR_DATA_DIR=<nas-data-folder>
```

This is the only value to set. The container path (`/data`), the database and output paths, and the app's own settings (cache, backups, demo seed) are already set in the compose file or the image, so they don't go in `.env`.

Copy `docker-compose.yml` from the repo into `<compose-folder>`.

## 3. Copy the current database across (first time only)

Do this once, before the first start, so the existing data comes across.

1. Find the current database on the Mac (the file the app uses today, `short_editor.db`).
2. Copy it into the data folder under the name the container expects, `short_editor.db`:

```
scp <local-path-to>/short_editor.db <nas-user>@<nas-host>:<nas-data-folder>/short_editor.db
ssh <nas-user>@<nas-host> "sudo chown 1000:1000 <nas-data-folder>/short_editor.db"
```

Do this before the first `docker compose up -d`, so the app opens the copied file and doesn't create an empty one.

## 4. Make the GHCR package public (once)

The NAS pulls `ghcr.io/ioroot/shorteditor` without logging in, so the package must be public. Do this once, on GitHub:

1. Open the package page for `shorteditor` under the owner's GitHub packages.
2. Choose Package settings, then Change visibility, then Public.

After that, the NAS doesn't need a GitHub login.

## 5. Install Tailscale on the NAS

Install Tailscale from the NAS's app store or package feed, sign in with your own account, and note the NAS's Tailscale address `<tailscale-ip>`. Use that address, not the LAN IP, to reach the app from outside the house.

The app isn't exposed to the internet. Tailscale is the only remote route.

## 6. Start and update

First start:

```
cd <compose-folder>
docker compose pull
docker compose up -d
```

The app is then on port 8000 of the NAS: `http://<nas-ip>:8000` on the LAN, or `http://<tailscale-ip>:8000` over Tailscale.

Each update:

```
cd <compose-folder>
docker compose pull && docker compose up -d
```

Each start makes a backup of the database into `<nas-data-folder>/backups`, named with the image sha. Only the newest 10 are kept.

## 7. Going back to an earlier build

Every build is tagged with its full commit sha, as well as `latest`. To go back, change the `image:` line in `docker-compose.yml` to the sha you want, then bring it up:

```
image: ghcr.io/ioroot/shorteditor:<full-commit-sha>
```

```
cd <compose-folder>
docker compose up -d
```

The sha is in the backup file name, so you can match a backup to the build it was made with. Put `latest` back in the `image:` line to return to the newest build.

## 8. After the move: press Test in Postiz

The Postiz connection has a LAN URL setting. From the NAS it should still work, but after the move, open the app's Settings, go to the Postiz section, and press Test. Fix the URL if the test fails.

## 9. Mac as an SSH worker

The NAS runs FFmpeg on the Mac over SSH, and that same SSH worker is the only link to the Mac. It browses the Mac's folders, reads the clips and makes previews over this connection. No Mac password is needed.

**On the Mac**

1. Turn on Remote Login in System Settings, under General, then Sharing.
2. Check that FFmpeg is at `/opt/homebrew/bin/ffmpeg` and `/opt/homebrew/bin/ffprobe`.

**On the NAS**

3. Create a worker key with no passphrase: `ssh-keygen -t ed25519 -N "" -C shorteditor-nas-worker -f ~/.ssh/shorteditor_mac`
4. Add the public key to the Mac's `~/.ssh/authorized_keys`, limited to the NAS's address: `from="<nas-ip>",no-agent-forwarding,no-port-forwarding,no-X11-forwarding <public key>`
5. Test the login, which also records the Mac's host key: `ssh -i ~/.ssh/shorteditor_mac <mac-user>@<mac-ip> ffmpeg -version`

**In the app**

6. Set `SHORT_EDITOR_SECRET` in the NAS `.env` before you paste a key. Generate it with `openssl rand -hex 32`. Changing it later makes the pasted key unreadable, so paste the key again if you do.
7. In Settings, then Workers, add the Mac with its address, user, and the two FFmpeg paths. Paste the contents of `~/.ssh/shorteditor_mac`, then click Test connection.
