import Datenverarbeitung.dielen as pu

class Application:
    def __init__(self, name, version,description, developers, maintainer, tags):
        self.name = name
        self.version = version
        self.description = description
        self.developers = developers
        self.maintainer = maintainer
        self.tags = tags

def status(self):
    return( f"{self.name} {self.version}: {self.description} \n"
            f"Team: {', '.join(self.developers)} \n"
            f"Maintainer: {self.maintainer} \n"
            f"Tags: {', '.join(self.tags)} \n"
    )

if __name__ == "__main__":
    pu.ParquetUmwandlung().alle_mat_zu_parquet()                   # Filterung an -> sorted_data
    # pu.ParquetUmwandlung(filterung=False).alle_mat_zu_parquet()  # Filterung aus -> data
