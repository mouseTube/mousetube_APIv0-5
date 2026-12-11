<h1 align="center">mouseTube_APIv0-5</h1>

![Build Passing](https://img.shields.io/github/actions/workflow/status/mouseTube/mousetube_APIv0-5/ci.yml?branch=main)
[![Made with Django](https://img.shields.io/badge/Made%20with-Django-blue)](https://www.djangoproject.com/)
[![Made with Django REST framework](https://img.shields.io/badge/Made%20with-Django%20REST%20framework-blue)](https://www.django-rest-framework.org/)
[![Documentation](https://img.shields.io/badge/docs-available-brightgreen)](https://mousetube.github.io/mousetube_APIv0-5/)

A temporary version of mouseTube API

<p align="center">
  <img src="documentation/docs/images/logo_mousetube_big.png"
     alt="Mousetube"
     width="50%"
     style="display: block; margin: 0 auto; background-color: white; border-radius: 10%;">
</p>

## What is mouseTube?

 **mouseTube** is a database designed to facilitate sharing, archiving, and analyzing raw recording files of rodent ultrasonic vocalizations following the FAIR (Findable, Accessible, Interoperable, Reusable) principles ([Wilkinson et al., 2016](https://doi.org/10.1038/sdata.2016.18)).


## Installation

### 1. Create a Python environment

We recommend creating a virtual environment to isolate the project's dependencies.

```bash
# Create a virtual environment
python3 -m venv .venv

# Activate it
# On Linux/macOS:
source .venv/bin/activate
```

### 2. Create a `.env` file

Create a `.env` file at the root of the project and fill in the following variables:

```env
DEBUG=
ALLOWED_HOSTS=
DB_ENGINE=django.db.backends.mysql
DB_ROOT_PASS=
DB_NAME=
DB_USER=
DB_PASSWORD=
DB_HOST=127.0.0.1
DB_PORT=3306
DB_SSL=True
```

### 3. Install and start MariaDB

Before proceeding, ensure that MariaDB is installed and running. If it's not installed, use the following commands:

```bash
# Install MariaDB (if not already done)
sudo apt-get update
sudo apt-get install mariadb-server

# Start the MariaDB service
sudo systemctl start mariadb

# Verify MariaDB is running
sudo systemctl status mariadb
```

### 4. Install system dependencies

You will need to install some system dependencies before installing **mousetube_api**:

```bash
# Install necessary dependencies for MariaDB integration
sudo apt-get install pkg-config
sudo apt-get install libmariadb-dev
```

### 5. Install Python dependencies

Once the system dependencies are installed, install **mousetube_api** and its Python dependencies:

```bash
pip install -e .
```

### 6. Run the server in development mode

Finally, start the Django development server:

```bash
mousetube_api runserver
```
## Docker Alternative FullStack Installation

1. Clone the repositories:

   ```bash
   git clone https://github.com/mouseTube/mousetube_APIv0-5.git
   git clone https://github.com/mouseTube/mousetube_frontendv0-5.git
   ```

2. Add a .env file in the mousetube_APIv0-5 folder as described earlier in the section "2. Create a .env file".

3. Add a .env file in the mousetube_frontendv0-5 folder with the following content:

   ```env
   DEBUG=true
   NUXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api
   ```

4. Navigate to the mousetube_APIv0-5 folder and run the following command to build the Docker image and start all required services:

   ```bash
   docker compose up --build
   ```

### Docker Stop and Clean Up

To stop the running containers:

```bash
docker compose down
```

To stop and remove all containers, networks, and volumes created by Docker Compose:

```bash
docker compose down -v
```

To remove all unused Docker images and free up space (optional):

```bash
docker image prune -a
```

**⚠️ Warning:** `docker image prune -a` will remove **all** images not currently used by any container. Use it only if you're sure you don't need them anymore.


## Two-factor sign-in of /admin/

1. Put a long random `ADMIN_OTP_KEY` in `.env` (`openssl rand -hex 32`), then recreate the API
   container: `docker compose up -d --force-recreate web` (a plain `restart` keeps the old values).
2. For each administrator: `docker compose exec web python manage.py admin_otp <username>`,
   and type the key in an authenticator app (Aegis, Google Authenticator...).
3. Sign in to `/admin/` with the password and the 6-digit code.

Without the key, the sign-in asks for the password only. Changing the key asks everybody to
enroll again. If you are locked out, remove the key and recreate the container the same way.

## USV detections

Some recordings are published on Zenodo with the results of USV detectors (USVSEG, DeepSqueak...).
The API can serve them (`usv_detections` of a file, then `/api/file/<id>/usv/<tool>/` for the
calls); the pages of the site do not show them yet. After the first deployment, and whenever
results are added:

```bash
docker compose up -d --build web
docker compose exec web python manage.py import_usv
```

It reads only the result tables of each Zenodo record, not the sounds (several minutes: Zenodo
limits the requests), and writes them in `media/usv/`. The database is not changed. `--dry-run`
shows what would be found.

## Check out mouseTube's publications:

- Torquet N., de Chaumont F., Faure P., Bourgeron T., Ey E. mouseTube – a database to collaboratively unravel mouse ultrasonic communication [version 1; peer review: 2 approved]. F1000Research 2016, 5:2332 ([F1000Research Link](https://doi.org/10.12688/f1000research.9439.1)) (2016).


> **Info:**  
> This is a temporary version of **mouseTube**.  
> This version uses the same database as the initial version but with more recent and safer technologies. The main improvement is that data are now accessible without authentication.  
> If you want to share vocalization files, please contact us. This version does not allow to share files, but we can do it manually.  
> We are currently developing a new version with more functionalities.
