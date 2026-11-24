import numpy as np
import networkx as nx
import matplotlib.pyplot as plt
import pandas as pd


def plot_partition_graph(graph, partition=None, title="Partition Graph"):
    pos = nx.spring_layout(graph, seed=42)
    if partition is not None:
        set1, set2 = partition
        colors = ["red" if n in set1 else "blue" for n in graph.nodes()]
        nx.draw(graph, pos, node_color=colors, with_labels=True, node_size=500)
    else:
        nx.draw(graph, pos, with_labels=True, node_size=500)
    plt.title(title)
    plt.show()


def analyze_partition_result(distribution, numbers, graph, name):
    best_bitstring = max(distribution, key=distribution.get)
    bits = [int(b) for b in best_bitstring]
    set1 = [numbers[i] for i in range(len(bits)) if bits[i] == 0]
    set2 = [numbers[i] for i in range(len(bits)) if bits[i] == 1]
    diff = abs(sum(set1) - sum(set2))
    return best_bitstring, set1, set2, diff, diff


def analyze_error_mitigation_result(experiment, graph, name):
    if experiment is None:
        return {"name": name, "loss": None, "cut_size": None}
    return {"name": name, "loss": float(experiment[0]) if experiment[0] is not None else None, "cut_size": None}


def compare_error_mitigation_methods(results, baseline_key="No EM"):
    df = pd.DataFrame(results).T
    df.columns = ["Loss"]
    return df


def print_comparison_summary(df):
    print(df)


def plot_error_mitigation_comparison(df):
    df.plot(kind="bar")
    plt.title("Error Mitigation Comparison")
    plt.ylabel("Loss")
    plt.tight_layout()
    plt.show()


def get_partitions(experiment):
    if experiment is None or len(experiment) < 3:
        return None, None, 0
    par0 = experiment[1][0] if len(experiment[1]) > 0 else None
    par1 = experiment[1][1] if len(experiment[1]) > 1 else None
    return par0, par1, 0


def calc_cut_size(graph, par0, par1):
    cut_size = 0.0
    for u, v, d in graph.edges(data=True):
        w = d.get("weight", 1)
        if (par0 is not None and u in par0 and v in par1) or \
           (par0 is not None and u in par1 and v in par0):
            cut_size += w
    return cut_size
