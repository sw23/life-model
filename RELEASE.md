# Release Process

This document describes the steps to create a new release and publish the `life-model` package to PyPI.

## Overview

The release process uses GitHub Actions workflows that you run by hand from a Git tag. Pushing the tag starts nothing. The workflows build the distribution files and publish them, so you don't need to build packages locally.

## Prerequisites

- All changes are merged to the `main` branch
- All tests are passing
- Version number is decided (e.g., `1.2.3`)
- The citation in `README.md` names that version (PyPI shows the README of the release)

## Release Steps

### 1. Create and Push a Git Tag

Create a Git tag with the version number. The tag determines the package version, and is what you run the publishing workflows from (steps 2 and 4):

```bash
# Ensure you're on the main branch and up to date
git checkout main
git pull

# Create a tag with the version number (must start with 'v')
git tag v1.2.3

# Push the tag to GitHub
git push origin v1.2.3
```

**Important:** The tag name must follow the format `vX.X.X` (e.g., `v1.2.3`) or the workflows will fail validation.

### 2. Test the Release on TestPyPI (Recommended)

Before publishing to the production PyPI, test the release on TestPyPI:

1. Go to the [Actions tab](https://github.com/sw23/life-model/actions) on GitHub
2. Select the **"Publish Python distribution to TestPyPI"** workflow
3. Click the **"Run workflow"** dropdown
4. Select the tag you just created (e.g., `v1.2.3`)
5. Click **"Run workflow"**

The workflow will validate the tag, build the distribution files (wheel and source tarball), and publish to [TestPyPI](https://test.pypi.org/p/life-model).

### 3. Verify the Test Release

Install and test the package from TestPyPI to ensure it works correctly:

```bash
pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ life-model==1.2.3
```

Run your tests or manually verify the package functionality.

### 4. Publish to Production PyPI

Once you've verified the test release works correctly:

1. Go to the [Actions tab](https://github.com/sw23/life-model/actions) on GitHub
2. Select the **"Publish Python distribution to PyPI"** workflow
3. Click the **"Run workflow"** dropdown
4. Select the same tag (e.g., `v1.2.3`)
5. Click **"Run workflow"**

The workflow will:
- Validate the tag format
- Build the distribution files
- Publish to [PyPI](https://pypi.org/p/life-model)
- Create a GitHub Release with auto-generated release notes
- Sign the distribution files with Sigstore
- Upload the distribution files and signatures to the GitHub Release
- Build, test and publish the web app to GitHub Pages

The package will be available on PyPI at `https://pypi.org/project/life-model/`
The GitHub Release will be available at `https://github.com/sw23/life-model/releases/`

### If a Job Fails

A version can be uploaded to PyPI (and to TestPyPI) only once: a file there cannot be replaced, even after it is deleted. Open the failed run and use **"Re-run failed jobs"**, which also runs the jobs that were waiting on the failed one. Don't use **"Re-run all jobs"** once anything has been uploaded: it builds new files and tries to upload them again. A re-run uses the tagged code, so a fix to the code or a workflow needs a new tag.

- **Build Distribution:** nothing has been published. Re-run it if the failure was temporary. Otherwise fix it on `main` and tag again (a new version number if this one is already on TestPyPI).
- **Publish to PyPI:** check [PyPI](https://pypi.org/p/life-model) for the version. If it is not there, re-run the failed jobs. If only some of its files are there and the re-run is refused, release a new patch version.
- **Make Signed GitHub Release:** the version is already on PyPI. If the run got as far as creating the GitHub Release, delete the release but keep the tag (`gh release delete v1.2.3`), because the job cannot create it twice. Then re-run the failed jobs.
- **Publish the web app:** the package and the GitHub Release are done. Re-run the failed jobs, or run the **"Web app"** workflow by hand from the tag (or from `main`, which publishes what is on `main`).
