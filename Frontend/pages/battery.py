import streamlit as st
import matplotlib.pyplot as plt
import numpy as np

st.title("detailierte Akku Werte")

x = np.linspace(-5,5,100)

y1 = x**2
y2 = x-4
y3 = x-1

#tabs are used to organize columns


#1st row for temperature graphs
st.subheader("Temperatur Werte")
#column definition for layout of battery cell temperature graphs
col1, col2, col3 = st.columns(3)

with col1:
    fig1, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Temp Cell 0")
    ax.grid(True)

    st.pyplot(fig1)

    fig2, ax = plt.subplots()
    ax.plot(x,y2)
    ax.set_title("Temp Cell 1")
    ax.grid(True)

    st.pyplot(fig2)

with col2:
    fig3, ax = plt.subplots()
    ax.plot(x,y2)
    ax.set_title("Test3")
    ax.grid(True)

    st.pyplot(fig2)

    fig4, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig4)

with col3:
    fig5, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig5)

    fig6, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig6)

#2nd row for cell voltage graphs
st.subheader("Zellspannungen")
col1 , col2, col3 = st.columns(3)

with col1:
    fig1, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Test 1")
    ax.grid(True)

    st.pyplot(fig1)

    fig2, ax = plt.subplots()
    ax.plot(x,y2)
    ax.set_title("Test 2")
    ax.grid(True)

    st.pyplot(fig2)

with col2:
    fig3, ax = plt.subplots()
    ax.plot(x,y2)
    ax.set_title("Test3")
    ax.grid(True)

    st.pyplot(fig3)

    fig4, ax = plt.subplots()
    ax.plot(x,y3)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig4)

with col3:
    fig5, ax = plt.subplots()
    ax.plot(x,y1)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig5)

    fig6, ax = plt.subplots()
    ax.plot(x,y2)
    ax.set_title("Test4")
    ax.grid(True)

    st.pyplot(fig6)