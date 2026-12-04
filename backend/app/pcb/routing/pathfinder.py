"""Deterministic 2-layer A* pathfinder with via and turn penalties."""
from __future__ import annotations

import heapq
import time
from typing import Dict, List, Optional, Tuple

from .grid import RoutingGrid

# 8-connected planar moves: (dx, dy, base_cost)
_MOVES: List[Tuple[int, int, float]] = [
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, 1.4142),
    (1, -1, 1.4142),
    (-1, 1, 1.4142),
    (-1, -1, 1.4142),
]


def find_path(
    grid: RoutingGrid,
    start_x: float,
    start_y: float,
    start_layers: List[str],
    end_x: float,
    end_y: float,
    end_layers: List[str],
    net_code: int,
    via_cost: float = 10.0,
    turn_cost: float = 0.5,
    max_expansions: int = 80000,
    stats: Optional[Dict[str, int]] = None,
    deadline: Optional[float] = None,
    history_cost: Optional[Dict[Tuple[int, int, int], float]] = None,
    via_size_mm: float = 0.8,
    via_drill_mm: float = 0.4,
    layer_dir_bias: Optional[Dict[int, str]] = None,
    non_preferred_dir_penalty: float = 0.0,
) -> Optional[List[Tuple[int, int, int]]]:
    """Find a deterministic path [(layer_idx, gx, gy), ...] using 3D A*."""
    started = time.perf_counter()
    sx, sy = grid.to_grid(start_x, start_y)
    ex, ey = grid.to_grid(end_x, end_y)

    s_indices = [grid.layer_to_idx[l] for l in start_layers if l in grid.layer_to_idx]
    e_indices = {
        grid.layer_to_idx[l] for l in end_layers
        if l in grid.layer_to_idx and (
            (sx == ex and sy == ey and grid.layer_to_idx[l] in s_indices)
            or grid.is_passable(grid.layer_to_idx[l], ex, ey, net_code)
        )
    }
    if not s_indices or not e_indices:
        if stats is not None:
            stats["expansions"] = 0
            stats["duration_seconds"] = time.perf_counter() - started
        return None

    x_distances = [abs(x - ex) for x in range(grid.nx)]
    y_distances = [abs(y - ey) for y in range(grid.ny)]
    diagonal_adjustment = [i * (1.4142 - 2.0) for i in range(min(grid.nx, grid.ny))]
    start_dx, start_dy = x_distances[sx], y_distances[sy]
    initial_f = start_dx + start_dy + diagonal_adjustment[min(start_dx, start_dy)]
    layer_lower_bounds = [0.0 if li in e_indices else max(0.0, via_cost) for li in range(len(grid.layers))]

    # State: (layer_idx, gx, gy), tie-broken deterministically
    open_heap: List[Tuple[float, int, Tuple[int, int, int], float, Optional[Tuple[int, int]]]] = []
    g_score: Dict[Tuple[int, int, int], float] = {}
    came_from: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    counter = 0

    for li in s_indices:
        st = (li, sx, sy)
        g_score[st] = 0.0
        heapq.heappush(open_heap, (initial_f + layer_lower_bounds[li], counter, st, 0.0, None))
        counter += 1

    cells = grid.cells
    gnx = grid.nx
    gny = grid.ny
    infinity = float("inf")
    via_targets = [tuple(nl for nl in range(len(cells)) if nl != cl) for cl in range(len(cells))]
    moves_by_layer = []
    for cl in range(len(cells)):
        bias = layer_dir_bias.get(cl) if layer_dir_bias else None
        moves = []
        for dx, dy, cost in _MOVES:
            penalty = 0.0
            if non_preferred_dir_penalty > 0:
                if bias == "horizontal" and dy:
                    penalty = non_preferred_dir_penalty * (0.5 if dx else 1.0)
                elif bias == "vertical" and dx:
                    penalty = non_preferred_dir_penalty * (0.5 if dy else 1.0)
            moves.append(((dx, dy), cost, penalty))
        moves_by_layer.append(moves)
    expansions = 0
    while open_heap and expansions < max_expansions:
        if deadline is not None and (expansions & 1023) == 0 and time.perf_counter() > deadline:
            break
        _, _, current, queued_g, prev_dir = heapq.heappop(open_heap)
        # A state can be queued more than once before its best score reaches
        # the heap.  Do not spend expansion budget exploring superseded routes.
        # This only removes dominated work; occupancy and all physical checks
        # remain unchanged.
        if queued_g > g_score[current]:
            continue
        expansions += 1
        cl, cx, cy = current

        if cx == ex and cy == ey and cl in e_indices:
            if stats is not None:
                stats["expansions"] = expansions
                stats["duration_seconds"] = time.perf_counter() - started
            path = [current]
            while current in came_from:
                current = came_from[current]
                path.append(current)
            path.reverse()
            return path

        cur_g = queued_g
        layer_grid = cells[cl]

        # Planar neighbors
        for direction, step_cost, dir_pen in moves_by_layer[cl]:
            dx, dy = direction
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < gnx and 0 <= ny < gny):
                continue
            val = layer_grid[nx][ny]
            if val != 0 and val != net_code:
                continue
            if dx != 0 and dy != 0:
                v1 = layer_grid[cx + dx][cy]
                v2 = layer_grid[cx][cy + dy]
                if (v1 != 0 and v1 != net_code) or (v2 != 0 and v2 != net_code):
                    continue
            nxt = (cl, nx, ny)
            t_pen = turn_cost if (prev_dir is not None and prev_dir != direction) else 0.0
            h_pen = history_cost.get(nxt, 0.0) if history_cost else 0.0
            tentative_g = cur_g + step_cost + t_pen + h_pen + dir_pen
            if tentative_g < g_score.get(nxt, infinity):
                g_score[nxt] = tentative_g
                came_from[nxt] = current
                hx, hy = x_distances[nx], y_distances[ny]
                f = tentative_g + (hx + hy + diagonal_adjustment[hx if hx < hy else hy]) + layer_lower_bounds[cl]
                heapq.heappush(open_heap, (f, counter, nxt, tentative_g, direction))
                counter += 1

        # Layer transitions (vias)
        tentative_g = cur_g + via_cost
        for nl in via_targets[cl]:
            nxt = (nl, cx, cy)
            if tentative_g < g_score.get(nxt, infinity) and grid.can_place_via(
                cx, cy, net_code, cl, nl, via_size_mm=via_size_mm, via_drill_mm=via_drill_mm
            ):
                g_score[nxt] = tentative_g
                came_from[nxt] = current
                hx, hy = x_distances[cx], y_distances[cy]
                f = tentative_g + (hx + hy + diagonal_adjustment[hx if hx < hy else hy]) + layer_lower_bounds[nl]
                heapq.heappush(open_heap, (f, counter, nxt, tentative_g, None))
                counter += 1

    if stats is not None:
        stats["expansions"] = expansions
        stats["duration_seconds"] = time.perf_counter() - started
    return None
