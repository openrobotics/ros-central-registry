"""Run the executable given as argv[1] with the remaining arguments."""
import os
import sys

os.execv(sys.argv[1], sys.argv[1:])
