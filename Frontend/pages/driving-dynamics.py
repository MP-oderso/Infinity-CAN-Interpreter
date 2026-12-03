import streamlit as st
import matplotlib.pyplot as plt
import numpy as np
import trimesh
import plotly.graph_objects as go
import pandas as pd

st.title("3D Darstellung")

#importing test ai csv file from folder testData in Frontend 
df = pd.read_csv("testData/motionTest.csv")

#calculating t max for slider
t_max = int(df["time_s"].max())

#loading stl model into python
mesh = trimesh.load_mesh("../Silicia4_optimized.stl")
#read vertices and triangles
vertices = mesh.vertices
faces = mesh.faces

#columns for streamlit layout
col1, col2 = st.columns([1,1])

#slider for time
time = st.slider(
    "Zeit [s]",
    min_value=0,
    max_value=t_max,
    value=0,
    step=1
)

#loading correct values for selected time
row = df.loc[df["time_s"]== time].iloc[0] 

#writing current values into variables, using row[]
yaw = row["yaw_deg"]
roll = row["roll_deg"]

#translating degree values into rad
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




#line of all points of data until current time in slider
map_def = df.loc[
    df["time_s"] <= time,
    ["latitude_deg","longitude_deg"]
                 ].copy()

#changing columns in st map
map_def.columns = ["lat", "long"]

#color and size of trail
map_def["color"] = "#3388ff"
map_def["size"] = 20


current_position=pd.DataFrame({
    "lat": [row["latitude_deg"]],
    "long":[row["longitude_deg"]],
    "color": ["#ff0000"],
    "size":[90]
})

#adding current position to streamlit map
map_def = pd.concat(
    [map_def, current_position],
    ignore_index=True
)




with col1:
#displaying it using streamlit
    st.subheader("Beschleunigung")
    st.plotly_chart(fig, use_container_width=True)

with col2:
#map implementation
    st.subheader("GPS")
#displaying map in streamlit with st.map
    st.map(
    map_def,
    latitude="lat",
    longitude="long",
    color="color",
    size="size",
    zoom=14

)
 
    g_value = 0.2
    fig =go.Figure(go.Indicator(
    mode="gauge+number",
    value=g_value,
    title={"text":"x Beschleunigung"},
    number={"suffix":"G"},
    gauge={
        "axis":{"range": [-1,1]},
        "bar":{"color": "blue"},
        "steps": [
            {"range": [-1,-0.5],"color":"red"},
            {"range": [-0.5,0.5],"color":"orange"},
            {"range": [0.5,1],"color":"red"}

        ]
    }
))

