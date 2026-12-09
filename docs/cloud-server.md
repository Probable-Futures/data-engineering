# Building and publishing on a cloud server

The heavy part of the pipeline is moving files. The input data comes down from Woodwell's Google
bucket, and the built maps go up to Mapbox at about 0.5 GB per indicator per family. On a slow
connection that takes days. This guide sets up a server in AWS that does the downloading,
building and uploading. Your laptop only sends it commands.

Three scripts in [`infra/hires-server/`](../infra/hires-server/) do the work:

| Script | Runs on | Does |
|---|---|---|
| `server.sh` | your laptop | creates, connects to, stops, starts and deletes the server |
| `setup.sh` | the server, once | installs everything, asks for the Mapbox token and your Google sign-in, runs the tests |
| `download-data.sh` | the server | downloads the stores, the ERA5 files and the live v3 exports |

## What it costs

| State | Cost |
|---|---|
| Running (`m7g.2xlarge`: 8 CPUs, 32 GB memory) | about $0.33 an hour |
| Stopped | the 300 GB disk only, about $24 a month |
| Deleted | nothing |

Downloading from the Google bucket also costs the bucket's owner about $0.12 per GB; that is a few
dollars for the whole bucket.

## 1. On your laptop, once

```bash
brew install --cask session-manager-plugin   # lets server.sh connect without SSH
aws sts get-caller-identity                   # must show the Probable Futures account
infra/hires-server/server.sh upload-era5      # the ERA5 files (920 MB) to S3, for the server
```

The ERA5 files exist only on a laptop, so they go up through S3. That is the one big upload from
your connection. If it drops, run it again: finished files are skipped. Skip it if you are not
building the `era5*` families yet.

## 2. Create the server

```bash
infra/hires-server/server.sh launch
```

This creates an Ubuntu 24.04 server named `hires-maps-server` in **us-east-1**, the account's only
region with a ready-made network, which also sits next to the Google bucket. It also creates an IAM
role and a security group, both named `hires-maps-server`. The security group lets nothing in from
the internet: you reach the server through AWS Session Manager. It takes about two minutes.

For a different size, set `HIRES_SERVER_TYPE` or `HIRES_SERVER_DISK_GB` before `launch`.

## 3. Connect

```bash
infra/hires-server/server.sh connect
```

You land in a shell on the server as `ubuntu`, inside a **tmux** session. Anything you run there
keeps running if your connection drops or you close the terminal. Run `connect` again and you are
back where you were.

| Keys | Does |
|---|---|
| `Ctrl-b d` | leave; everything keeps running |
| `Ctrl-b c` | open a new window |
| `Ctrl-b n` / `Ctrl-b p` | next / previous window |
| mouse wheel | scroll back through output (hold `Option` to select text) |

## 4. Set it up, once

On the server:

```bash
git clone --branch feat-gfdl-maps https://github.com/Probable-Futures/data-engineering.git ~/work/data-engineering
~/work/data-engineering/infra/hires-server/setup.sh
```

Use `main` instead of `feat-gfdl-maps` once that branch is merged. The script stops twice to ask
for something:

1. **The Mapbox token.** Paste `MAPBOX_ACCESS_TOKEN` from `vector-tiles/.env` on your laptop.
2. **Your Google sign-in.** It prints a link. Open it on your laptop, sign in with the Google
   account that can read the bucket, and paste the code back.

It ends by running the `hires-maps` tests. When they pass, open a new tmux window (`Ctrl-b c`) so
the `hires-maps` command is on your PATH.

## 5. Download the data

```bash
~/work/data-engineering/infra/hires-server/download-data.sh
hires-maps coverage
```

This fetches all 29 indicator folders from the Google bucket, about 10 GB per model at today's
sizes. It also copies the live v3 exports (8.6 GB) and the ERA5 files from the org's S3 bucket. It
puts everything where the builds look by default, so nothing needs configuring. Run it again at
any time: files already on disk are skipped. To fetch only some indicators, name them:
`download-data.sh wettest-day snowy-days`.

`hires-maps coverage` then lists what can be built.

## 6. Build and publish

The commands are the same as on a laptop; [`commands.md`](commands.md) has every family and its id
list. Builds run from `~/work/data-engineering/hires-maps`, publishing from
`~/work/data-engineering/vector-tiles`.

For a long batch, write the output to a log and stop the server when it finishes. You then pay only
for the hours it ran, even if you are not watching:

```bash
mkdir -p ~/logs
cd ~/work/data-engineering/hires-maps
( hires-maps build-all --model gfdl --pyramid &&
  cd ../vector-tiles && npm run create-tilesets -- 40101 40601 --gfdl
) 2>&1 | tee ~/logs/gfdl.log; sudo poweroff
```

`sudo poweroff` stops the server whether the batch worked or not. After `server.sh start`, read the
log with `less ~/logs/gfdl.log`.

To pick up code changes, run `git pull` in `~/work/data-engineering`.

## 7. Stop, start, delete

```bash
infra/hires-server/server.sh stop     # done for now: disk kept, about $24 a month
infra/hires-server/server.sh start    # back to work; everything on disk is still there
infra/hires-server/server.sh status
infra/hires-server/server.sh delete   # finished: removes the server and its disk
```

To keep the built files before deleting, copy them to the org bucket from the server. This
overwrites files of the same name already there:

```bash
aws --region us-west-2 s3 sync ~/work/data-engineering/data/mapbox/mts \
  s3://global-pf-data-engineering/downscaled-datasets/ --exclude 'old-geojson/*'
```

`delete` keeps the IAM role and the security group, which cost nothing; the next `launch` reuses
them.

## When something goes wrong

| Symptom | Fix |
|---|---|
| `connect` asks for the Session Manager plugin | `brew install --cask session-manager-plugin` |
| `TargetNotConnected` just after `start` or `launch` | wait a minute and connect again |
| `gcloud` says permission denied / 403 | the signed-in Google account cannot read the bucket. Check it with `gcloud auth list`, sign in with the right one with `gcloud auth login --no-launch-browser`, or ask Carlos for access |
| `skip '<slug>'` with a zarr `GroupNotFoundError` | that store was cut off mid-download; `download-data.sh <slug>` fills in the missing files |
| disk full (`df -h /` shows 100%) | delete built files that are already published, or grow the disk: AWS console → EC2 → Volumes → `hires-maps-server` → Modify, then on the server `sudo growpart /dev/nvme0n1 1 && sudo resize2fs /dev/nvme0n1p1` |
