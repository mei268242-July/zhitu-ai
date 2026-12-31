import sys, traceback, os
os.chdir(r"C:\Users\毛衣且加绒\Desktop\新建文件夹 (6)\backend")
sys.path.insert(0, os.getcwd())

log_path = os.path.join(os.getcwd(), "check_result.txt")
with open(log_path, "w", encoding="utf-8") as f:
    try:
        from neo4j_client import get_full_graph, get_graph_stats, mark_node
        f.write("neo4j_client: OK\n")
    except Exception as e:
        f.write(f"neo4j_client FAIL: {e}\n{traceback.format_exc()}\n")

    try:
        from routes.teacher import router
        f.write("routes.teacher: OK\n")
    except Exception as e:
        f.write(f"routes.teacher FAIL: {e}\n{traceback.format_exc()}\n")

    try:
        from qwen_client import extract_knowledge
        f.write("qwen_client: OK\n")
    except Exception as e:
        f.write(f"qwen_client FAIL: {e}\n{traceback.format_exc()}\n")

    try:
        import main
        f.write("main: OK\n")
    except Exception as e:
        f.write(f"main FAIL: {e}\n{traceback.format_exc()}\n")

print("Done, check check_result.txt")
