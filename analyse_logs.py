import statistics as stats
import numpy as np
import matplotlib.pyplot as plt
import math


input_file = "logs/20260305-145429-978152.glog"

with open(input_file, 'r', encoding='utf-8') as file:
    header = file.readline()
    header_words = header.split()
    date_of_match = header_words[0]
    time_of_match = header_words[1]

    bot1 = {
        "name"          :   header_words[-3],
        "#wins"         :   0,
        "#losses"       :   0,
        "winnings"      :   [],
        "lossings"      :   [],
        "awardings"     :   [],
        "#pre_folds"    :   0,
        "#post_folds"   :   0,
        "pre_fold_loss" :   []
    }

    bot2 = {
        "name"          :   header_words[-1],
        "#wins"         :   0,
        "#losses"       :   0,
        "winnings"      :   [],
        "lossings"      :   [],
        "awardings"     :   [],
        "#pre_folds"    :   0,
        "#post_folds"   :   0,
        "pre_fold_loss" :   []
    }

    is_pre_flop = True
    
    for line in file:
        if "Round #" in line:
            is_pre_flop = True

        if "Flop" in line:
            is_pre_flop =False
        
        if "folds" in line:
            words = line.split()
            bot_folded = words[0]
            if bot_folded == bot1["name"] and is_pre_flop:
                bot1["#pre_folds"] += 1
            elif bot_folded == bot1["name"] and (not is_pre_flop):
                bot1["#post_folds"] += 1

            elif bot_folded == bot2["name"] and is_pre_flop:
                bot2["#pre_folds"] += 1
            elif bot_folded == bot2["name"] and (not is_pre_flop):
                bot2["#post_folds"] += 1


        if  "awarded" in line:
            words = line.split()
            gain = int(words[2])
            
            # if((gain * gain) <= 400):
            #     continue
        
            if(words[0] == bot1["name"]):
                if(gain > 0):
                    bot1["winnings"].append(gain)
                    bot1["#wins"] += 1

                else:
                    bot1["lossings"].append(gain)
                    bot1["#losses"] += 1
                    if is_pre_flop:
                        bot1["pre_fold_loss"].append(gain)
                    
                bot1["awardings"].append(gain)
            
            elif(words[0] == bot2["name"]):
                if(gain > 0):
                    bot2["winnings"].append(gain)
                    bot2["#wins"] += 1

                else:
                    bot2["lossings"].append(gain)
                    bot2["#losses"] += 1
                    if is_pre_flop:
                        bot2["pre_fold_loss"].append(gain)                    

                bot2["awardings"].append(gain)

            is_pre_flop = True
                
        
def plot_data(bot):
    bin_width = 50  # ← constant bin size

    start_W = np.floor(min(bot["winnings"]))
    end_W = np.ceil(max(bot["winnings"]))    
    bins_W = np.arange(start_W, end_W + bin_width, bin_width)

    start_L = np.floor(min(bot["lossings"]))
    end_L = np.ceil(max(bot["lossings"]))    
    bins_L = np.arange(start_L, end_L + bin_width, bin_width)

    plt.hist(bot["winnings"], bins = bins_W, color='green')
    plt.hist(bot["lossings"], bins = bins_L, color='red')

    plt.xlabel('Lossings/Winnings')
    plt.ylabel('Count')
    plt.title(f'{bot["name"]}')
    plt.show()

def sigmoid_sum(values : list, scale = 1000) -> float:
    result = 0

    for value in values:
        result += 1 / (1 + math.exp(- value / scale))

    return result 

def get_stats(bot :dict):
    mean_wins = stats.mean(bot["winnings"])
    mean_losses = stats.mean(bot["lossings"])
    mean_total = stats.mean(bot["awardings"])
    std_dev = stats.stdev(bot["awardings"])
    win_rate = 100 * bot["#wins"]/(bot["#wins"] + bot["#losses"])
    mean_pre_fold_loss = stats.mean(bot["pre_fold_loss"])
    total_awarded = sum(bot["awardings"])

    result = "winner" if (total_awarded > 0) else "loser"

    score_1000 = sigmoid_sum(bot["awardings"], 1000)
    score_500 = sigmoid_sum(bot["awardings"], 500)
    score_100 = sigmoid_sum(bot["awardings"], 100)
    
    print(f'{bot["name"]} ({result})')
    print(f"    win rate = {win_rate}%")
    print("")
    print(f"    total awarded = {total_awarded}")
    print(f"    average gained = {mean_total} +/- {std_dev:.2f}")
    print(f"    average wins = {mean_wins:.2f}")
    print(f"    average losses = {mean_losses:.2f}")
    print("")
    print(f'    number of pre flop folds = {bot["#pre_folds"]}')
    print(f'    number of post flop folds = {bot["#post_folds"]}')
    print(f"    average pre flop folds losses = {mean_pre_fold_loss:.2f}")
    print("")
    print(f"    Score (scale = 1000) = {score_1000:.2f}")

    print("")

    plot_data(bot)

def show_analysis(bot1, bot2):
    print(f'{bot1["name"]} VS {bot2["name"]}')
    print(f"{date_of_match}, {time_of_match}")
    print("")
    get_stats(bot1)
    get_stats(bot2)


if __name__ == "__main__":
    show_analysis(bot1, bot2)
    
    # print("'e' to exit ; bot# for data")
    # while(True):
    #     command = input("~ $  ").strip().lower()


    #     match command:
    #         case "e" | "E":
    #             break
            
    #         case "bot1":
    #             print(bot1["awardings"])

    #         case "bot2":
    #             print(bot2["awardings"])
            