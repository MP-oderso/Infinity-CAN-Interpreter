import streamlit as st
import matplotlib.pyplot as plt
import numpy as np
import trimesh
import plotly.graph_objects as go

st.title("3D Darstellung")

#loading stl model into python
mesh = trimesh.load_mesh("../Silicia4_optimized.stl")
#read vertices and triangles
vertices = mesh.vertices
faces = mesh.faces

#test slider
yaw = st.slider("yaw [°]",-180,180,0)
roll = st.slider("roll [°]",-180,180,0)

#degrees into radiants
yaw_rad = np.radians(yaw)
roll_rad = np.radians(roll)

#Matrix for Rotation
R_yaw = np.array([
    [np.cos(yaw_rad), -np.sin(yaw_rad), 0],
    [np.sin(yaw_rad),  np.cos(yaw_rad), 0],
    [0, 0, 1]
])

R_roll = np.array([
    [1, 0, 0],
    [0, np.cos(roll_rad), -np.sin(roll_rad)],
    [0, np.sin(roll_rad),  np.cos(roll_rad)]
])

R = R_yaw @ R_roll
rotated_vertices = vertices @ R.T

#3D display using plotly

fig = go.Figure(data=[
    go.Mesh3d(
        x=rotated_vertices[:, 0],
        y=rotated_vertices[:, 1],
        z=rotated_vertices[:, 2],
        i=faces[:, 0],
        j=faces[:, 1],
        k=faces[:, 2],
        color="lightblue",
        opacity=1
    )
])

#environment
fig.update_layout(
    scene=dict(
        aspectmode="data",
        xaxis_title="X",
        yaxis_title="Y",
        zaxis_title="Z"
    ),
    margin=dict(l=0, r=0, t=0, b=0)
)

#displaying it using streamlit
st.plotly_chart(fig, use_container_width=True)