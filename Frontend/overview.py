import streamlit as st
import matplotlib.pyplot as plt
import numpy as np



#no need for Page/ Button config, streamlit creates both per default if you use default folder names

st.title("Overview")

#st.subheader("Hier werden alle Daten allgemein dargestellt, zB Mittelwert Graphen")

st.write("Akku Temp avg")


def graph():
#x-Axis Definition
    x = np.linspace(-5, 5, 100)
    #start value, end value, amount of values

#function
    y = x+1

    fig, ax = plt.subplots()
    ax.plot(x, y)

    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.set_title("test")
    ax.grid(True)
#showing it in streamlit

    
    st.pyplot(fig)

graph()



#launch with streamlit run overview.py




