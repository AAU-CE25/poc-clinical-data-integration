"""Configure the visualization regression suite for headless execution."""
import matplotlib

# Tests verify figure generation and widget state without a desktop GUI.
matplotlib.use("Agg", force=True)
