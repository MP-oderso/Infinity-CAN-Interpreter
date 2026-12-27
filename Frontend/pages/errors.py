import streamlit as st
import pandas as pd
import duckdb

class errorread:
    error = False
    currenterror = None

    def __init__(self):
        #connection is memory, no permanent data
        self.con = duckdb.connect(":memory:")

    def error_load(self, data_path: str, signal: str):
        #creates a Table direktli from data_path and names it signal
        self.con.execute(f"CREATE OR REPLACE TABLE {signal} AS SELECT * FROM read_parquet('{data_path}');")
    
    def error_search(self, query: str):
       #filters the Table depending on query
        return self.con.execute(query).fetchall()

    def __del__(self):
        #delets connection if objekts is deletet
        if hasattr(self, "con"):
            self.con.close()
       
        
class errorcheck():
    def __init__(self):
       #connection in memory
       self.con = duckdb.connect(":memory:")
    
    def check(self, data_path: str):
            
            return (
                self.con.execute(f"""
                SELECT signal, wert, zeit
                FROM read_parquet('{data_path}')
                Where signal = 'AMS_Measurements_TSCD_VBAT' AND wert = 1.0
                """).df()
            )

    def __del__(self):
            #delets connection if objekts is deletet
            if hasattr(self, "con"):
                self.con.close()


class subButton(errorcheck):
    #def set():
    pass

#only testing needs implementation in backend
#loader= errorread()
#loader.error_load(data_path="data/Measurement_22.parquet", signal="error")
#erg = loader.error_search("SELECT * FROM error Where signal = 'AMS_Measurements_TSCD_VBAT' AND wert = 1.0")
#print(erg)

#loader1 = errorcheck()
#temp = loader1.check(data_path="data/Measurement_22.parquet")
#print(temp)

#result = duckdb.sql("DESCRIBE SELECT * FROM 'data/Measurement_22.parquet'").df()
#print(result)



st.title("Error- Analyse")

#importing test ai csv file from folder testData in Frontend 
df = pd.read_csv("testData/motionTest.csv")

#importing svg from spike
with open("testData/engine-warning-svgrepo-com.svg", "r", encoding="utf-8") as f:
    svg_content = f.read()

#calculating t max for slider
t_max = int(df["time_s"].max())

#slider for time
time = st.slider(
    "Zeit [s]",
    min_value=0,
    max_value=t_max,
    value=0,
    step=1
)

#main error
st.subheader("Status", text_alignment= "center")

#main error check 
#path of data with .errorcheck is missing!!
loader2 = errorcheck()
temp = loader2.check(data_path="../data/Measurement_22.parquet")

if temp.empty:
    
    col1, col2, col3 = st.columns([3, 1, 3])

    with col2:
        st.image(svg_content, caption="Motorwarnung", width=100)


#Engine warning by Dazzle UI
#Source: https://www.svgrepo.com/svg/533724/engine-warning/
#License: CC Attribution — https://www.svgrepo.com/page/licensing/#CC%20Attribution
#Author/source link: https://dazzleui.gumroad.com/l/dazzleiconsfree

errorlist = [
    ("Battery", "3"),
    ("Map", "2"),
    ("IMU", "0")
]


#sub catagories
# amount of rows
rows = 3

for i in range(0, len(errorlist), rows):        #errorlist needs implementation
    cols = st.columns(rows)
    
    for j in range(rows):
        index = i + j
        if index < len(errorlist):
            komponente, anzahl = errorlist[index]
            
            with cols[j]:
                
                with st.container(border=True):
                    st.subheader(komponente)
                    st.write(f"Fehler-Anzahl: **{anzahl}**")
                    
                    # maybe svg immages depending on the error
                    #if int(code) > 0:
                    #    st.markdown("⚠️")
                    #else:
                    #    st.markdown("✅")
