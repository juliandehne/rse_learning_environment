def deep_sum(data):
    total = 0
    try:
        for i in range(len(data)):
            item = data.pop(0)
            total = total + deep_sum(item)
    except:
        return data
    return total
