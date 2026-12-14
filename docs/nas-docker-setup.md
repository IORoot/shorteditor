# Running Short Editor on the NAS

This guide sets up the Short Editor container on the NAS, with the clip files still on the Mac. The image is built by CI and pulled by the NAS; nothing is built on the NAS.

Placeholders used below. Replace them with your own values and never commit the real ones:

- `<mac-ip>`: the Mac's LAN IP address (a reserved address in the router is best)
- `<mac-user>`: the Mac account that owns the clip drive
- `<share-name>`: the SMB share name you give the clip folder
- `<nas-user>`: the NAS admin account
- `<nas-clips-folder>`: where the NAS mounts the Mac share
- `<nas-data-folder>`: the NAS folder that holds the database, output, cache and backups
- `<compose-folder>`: the NAS folder that holds `docker-compose.yml` and `.env`

The container always sees two paths, which the compose file sets: the data folder at `/data` and the clip share at `/Volumes/Data`. The clip path the app stores is the Mac path, so the NAS must mount the share at `/Volumes/Data` as well (see step 2).

## 1. Share the clip drive from the Mac over SMB

1. On the Mac, open System Settings, then General, then Sharing, then File Sharing.
2. Add the clip folder (the one that is `/Volumes/Data` on the Mac) and give it a share name, `<share-name>`.
3. Under Options, tick "Share files and folders using SMB".
4. Add `<mac-user>` with read and write access.
5. Note the Mac's LAN IP `<mac-ip>`. Containers often can't resolve `.local` names, so use the IP, not `<mac-host>.local`.

## 2. Mount the share on the NAS so it returns after the Mac wakes

The NAS mounts the share at `<nas-clips-folder>`. It must come back on its own after the Mac sleeps and wakes, so use an automount with `nofail` rather than a one-off mount.

Use the NAS's own network-folder or remote-mount feature if it has one. Otherwise, from an admin shell, add a line like this to `/etc/fstab`:

```
//<mac-ip>/<share-name>  <nas-clips-folder>  cifs  credentials=/etc/smb-<share-name>.cred,uid=1000,gid=1000,iocharset=utf8,x-systemd.automount,x-systemd.idle-timeout=600,nofail,_netdev  0  0
```

The credentials file holds the Mac username and password, in the form:

```
username=<mac-user>
password=<mac-password>
```

Set its permissions to `600`. Then test it:

```
sudo mount -a
ls <nas-clips-folder>
```

The compose file mounts `<nas-clips-folder>` into the container at `/Volumes/Data` with rslave propagation, so the container sees the share when it appears and when it goes away. You don't need to restart the container when the Mac wakes.

## 3. Create the data folder with the container's owner

The container runs as user and group `1000`. The data folder must be owned by those numbers, or the app can't write its database.

```
sudo mkdir -p <nas-data-folder>
sudo chown -R 1000:1000 <nas-data-folder>
```

## 4. Set the compose variables

Put these in `<compose-folder>/.env`. Docker Compose reads it automatically from the folder that holds `docker-compose.yml`.

```
SHORT_EDITOR_DATA_DIR=<nas-data-folder>
SHORT_EDITOR_CLIPS_DIR=<nas-clips-folder>
```

These are the only two values to set. The container paths (`/data`, `/Volumes/Data`), the database and output paths, and the app's own settings (cache, backups, demo seed) are already set in the compose file or the image, so they don't go in `.env`.

Copy `docker-compose.yml` from the repo into `<compose-folder>`.

## 5. Copy the current database across (first time only)

Do this once, before the first start, so the existing data comes across.

1. Find the current database on the Mac (the file the app uses today, `short_editor.db`).
2. Copy it into the data folder under the name the container expects, `short_editor.db`:

```
scp <local-path-to>/short_editor.db <nas-user>@<nas-host>:<nas-data-folder>/short_editor.db
ssh <nas-user>@<nas-host> "sudo chown 1000:1000 <nas-data-folder>/short_editor.db"
```

Do this before the first `docker compose up -d`, so the app opens the copied file and doesn't create an empty one.

## 6. Make the GHCR package public (once)

The NAS pulls `ghcr.io/ioroot/shorteditor` without logging in, so the package must be public. Do this once, on GitHub:

1. Open the package page for `shorteditor` under the owner's GitHub packages.
2. Choose Package settings, then Change visibility, then Public.

After that, the NAS doesn't need a GitHub login.

## 7. Install Tailscale on the NAS

Install Tailscale from the NAS's app store or package feed, sign in with your own account, and note the NAS's Tailscale address `<tailscale-ip>`. Use that address, not the LAN IP, to reach the app from outside the house.

The app isn't exposed to the internet. Tailscale is the only remote route.

## 8. Start and update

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

## 9. Going back to an earlier build

Every build is tagged with its full commit sha, as well as `latest`. To go back, change the `image:` line in `docker-compose.yml` to the sha you want, then bring it up:

```
image: ghcr.io/ioroot/shorteditor:<full-commit-sha>
```

```
cd <compose-folder>
docker compose up -d
```

The sha is in the backup file name, so you can match a backup to the build it was made with. Put `latest` back in the `image:` line to return to the newest build.

## 10. After the move: press Test in Postiz

The Postiz connection has a LAN URL setting. From the NAS it should still work, but after the move, open the app's Settings, go to the Postiz section, and press Test. Fix the URL if the test fails.

## 11. Mac as an SSH worker, and the clips over SSH

The NAS can run FFmpeg on the Mac over SSH, and it can read the Mac's clips over the same connection with `sshfs`. This needs no Mac password, which is why it replaces the SMB mount in section 2 for the running setup. The SMB steps stay here only as a fallback.

**On the Mac**

1. Turn on Remote Login in System Settings, under General, then Sharing.
2. Check that FFmpeg is at `/opt/homebrew/bin/ffmpeg` and `/opt/homebrew/bin/ffprobe`.

**On the NAS**

3. Create a worker key with no passphrase: `ssh-keygen -t ed25519 -N "" -C shorteditor-nas-worker -f ~/.ssh/shorteditor_mac`
4. Add the public key to the Mac's `~/.ssh/authorized_keys`, limited to the NAS's address: `from="<nas-ip>",no-agent-forwarding,no-port-forwarding,no-X11-forwarding <public key>`
5. Test the login, which also records the Mac's host key: `ssh -i ~/.ssh/shorteditor_mac <mac-user>@<mac-ip> ffmpeg -version`

**Clips over sshfs**

The helper container is privileged, so it has root on the NAS. Run it only once you're happy with that. The key must be owned by root inside the container, because ssh refuses keys owned by another user. The container copies it.

```bash
docker run -d --name sshfs-clips --privileged --restart unless-stopped --device /dev/fuse \
  -v <nas-clips-folder>:/mnt/clips:rshared \
  -v <nas-home>/.ssh/shorteditor_mac:/run/worker_key:ro \
  -v <nas-home>/.ssh/known_hosts:/run/known_hosts:ro \
  alpine:3 sh -c "apk add --no-cache sshfs openssh-client >/dev/null && install -m 600 /run/worker_key /root/worker_key && install -m 600 /run/known_hosts /root/known_hosts && exec sshfs -f -o IdentityFile=/root/worker_key,UserKnownHostsFile=/root/known_hosts,StrictHostKeyChecking=yes,allow_other,reconnect,ServerAliveInterval=15,ServerAliveCountMax=3 <mac-user>@<mac-ip>:/Volumes/<share-name> /mnt/clips"
```

Check that the app container sees the clips at `/Volumes/Data`. Then give the clip folder's path inside `/Volumes/Data` to the collector as a Local source.

**In the app**

6. Set `SHORT_EDITOR_SECRET` in the NAS `.env` before you paste a key. Generate it with `openssl rand -hex 32`. Changing it later makes the pasted key unreadable, so paste the key again if you do.
7. In Settings, then Workers, add the Mac with its address, user, and the two FFmpeg paths. Paste the contents of `~/.ssh/shorteditor_mac`, then click Test connection.
