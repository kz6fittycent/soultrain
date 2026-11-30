#!/usr/bin/env python3

from setuptools import setup

setup(
    name="soultrain",
    version="2.0.0",
    description="Take a ride on the SOUL TRAIN",
    long_description=open("README.md").read(),
    long_description_content_type="text/markdown",
    license="MIT",
    packages=["libsoultrain"],
    scripts=["soultrain"],
    python_requires=">=3.8",
)
