class InvalidInput(ValueError):
    pass


class Problem(Exception):
    def __init__(self, code: str, action: str):
        super().__init__(action)
        self.code = code
